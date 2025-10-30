import os
import re
import asyncio
from typing import Optional, Dict
from urllib.parse import urlparse
from pathlib import Path
import httpx
from dotenv import load_dotenv

load_dotenv()


class RepoManager:
    """仓库管理器，支持GitHub和GitLab"""
    
    # 平台规则配置（可扩展）
    PLATFORM_PATTERNS = {
        "github": [r"github\.com", r"raw\.githubusercontent\.com"],
        "gitlab": [r"gitlab\.com", r"gitlab\."],
    }
    
    def __init__(
        self,
        github_token: str = None,
        gitlab_token: str = None,
        storage_path: str = None
    ):
        """
        初始化仓库管理器
        
        Args:
            github_token: GitHub访问令牌，默认从环境变量GITHUB_TOKEN读取
            gitlab_token: GitLab访问令牌，默认从环境变量GITLAB_TOKEN读取
            storage_path: 仓库存储根目录，默认为当前工作目录
        """
        self.github_token = github_token or os.getenv("GITHUB_TOKEN")
        self.gitlab_token = gitlab_token or os.getenv("GITLAB_TOKEN")
        self.storage_path = storage_path or os.getcwd()
        self.client = httpx.AsyncClient(timeout=30.0)
    
    def detect_platform(self, url: str) -> Optional[str]:
        """
        检测URL属于哪个平台
        
        Args:
            url: 仓库URL
            
        Returns:
            平台名称 ("github" 或 "gitlab")，无法识别返回None
        """
        url_lower = url.lower()
        
        for platform, patterns in self.PLATFORM_PATTERNS.items():
            if any(re.search(pattern, url_lower) for pattern in patterns):
                return platform
        
        return None
    
    async def is_valid_url(self, url: str) -> bool:
        """
        判断URL是否有效（验证格式和仓库可访问性）
        
        Args:
            url: 仓库URL
            
        Returns:
            是否为有效且可访问的仓库URL
        """
        try:
            # 1. 检查URL格式
            parsed = urlparse(url)
            if not parsed.scheme or not parsed.netloc:
                return False
            
            # 2. 检测平台
            if self.detect_platform(url) is None:
                return False
            
            # 3. 尝试获取仓库信息，验证可访问性
            repo_info = await self.get_repo_info(url)
            
            # 如果成功获取信息且没有错误，说明URL有效
            if repo_info and "error" not in repo_info:
                return True
            
            return False
            
        except Exception:
            return False
    
    def parse_repo_info(self, url: str) -> Optional[Dict[str, str]]:
        """
        解析仓库信息
        
        Args:
            url: 仓库URL
            
        Returns:
            包含platform、owner、repo和host的字典，解析失败返回None
        """
        platform = self.detect_platform(url)
        if not platform:
            return None
        
        # 解析URL获取域名
        parsed = urlparse(url)
        host = parsed.netloc or parsed.path.split('/')[0]
        
        # 匹配 owner/repo 格式
        # 支持：github.com/owner/repo, github.com/owner/repo.git
        pattern = r'[:/]([^/]+)/([^/]+?)(?:\.git)?/?$'
        match = re.search(pattern, url)
        
        if match:
            return {
                "platform": platform,
                "owner": match.group(1),
                "repo": match.group(2),
                "host": host
            }
        
        return None
    
    async def get_repo_info(self, url: str) -> Optional[Dict]:
        """
        获取仓库详细信息
        
        Args:
            url: 仓库URL
            
        Returns:
            仓库信息字典，失败返回None
        """
        repo_info = self.parse_repo_info(url)
        if not repo_info:
            return None
        
        platform = repo_info["platform"]
        owner = repo_info["owner"]
        repo = repo_info["repo"]
        host = repo_info["host"]
        
        try:
            if platform == "github":
                return await self._get_github_info(owner, repo, host)
            elif platform == "gitlab":
                return await self._get_gitlab_info(owner, repo, host)
        except Exception as e:
            return {"error": str(e)}
        
        return None
    
    async def _get_github_info(self, owner: str, repo: str, host: str) -> Dict:
        """获取GitHub仓库信息"""
        # 构建API URL：github.com -> api.github.com, 私域部署通常是 host/api/v3
        api_host = f"api.{host}" if host == "github.com" else f"{host}/api/v3"
        url = f"https://{api_host}/repos/{owner}/{repo}"
        headers = {}
        if self.github_token:
            headers["Authorization"] = f"token {self.github_token}"
        
        response = await self.client.get(url, headers=headers)
        
        if response.status_code == 200:
            data = response.json()
            return {
                "platform": "github",
                "name": data.get("name"),
                "full_name": data.get("full_name"),
                "description": data.get("description"),
                "private": data.get("private"),
                "default_branch": data.get("default_branch"),
                "language": data.get("language"),
                "stars": data.get("stargazers_count"),
                "url": data.get("html_url")
            }
        else:
            return {"error": f"GitHub API错误: {response.status_code}"}
    
    async def _get_gitlab_info(self, owner: str, repo: str, host: str) -> Dict:
        """获取GitLab仓库信息"""
        project_path = f"{owner}/{repo}"
        url = f"https://{host}/api/v4/projects/{project_path.replace('/', '%2F')}"
        headers = {}
        if self.gitlab_token:
            headers["PRIVATE-TOKEN"] = self.gitlab_token
        
        response = await self.client.get(url, headers=headers)
        
        if response.status_code == 200:
            data = response.json()
            return {
                "platform": "gitlab",
                "name": data.get("name"),
                "full_name": data.get("path_with_namespace"),
                "description": data.get("description"),
                "private": data.get("visibility") == "private",
                "default_branch": data.get("default_branch"),
                "language": None,  # GitLab API不直接提供
                "stars": data.get("star_count"),
                "url": data.get("web_url")
            }
        else:
            return {"error": f"GitLab API错误: {response.status_code}"}
    
    def repo_exists(self, url: str, storage_path: str = None) -> bool:
        """
        检测目标存储位置是否已有对应仓库
        
        Args:
            url: 仓库URL
            storage_path: 存储根目录路径，默认使用初始化时的路径
            
        Returns:
            是否已存在该仓库
        """
        storage_path = storage_path or self.storage_path
        repo_info = self.parse_repo_info(url)
        if not repo_info:
            return False
        
        # 构建仓库本地路径: storage_path/platform/owner/repo
        repo_path = Path(storage_path) / repo_info["platform"] / repo_info["owner"] / repo_info["repo"]
        
        # 检查路径是否存在
        if not repo_path.exists():
            return False
        
        # 检查是否为git仓库（可选验证）
        git_dir = repo_path / ".git"
        return git_dir.exists()
    
    def get_repo_path(self, url: str, storage_path: str = None) -> Optional[str]:
        """
        获取仓库的本地存储路径
        
        Args:
            url: 仓库URL
            storage_path: 存储根目录路径，默认使用初始化时的路径
            
        Returns:
            仓库本地路径，解析失败返回None
        """
        storage_path = storage_path or self.storage_path
        repo_info = self.parse_repo_info(url)
        if not repo_info:
            return None
        
        repo_path = Path(storage_path) / repo_info["platform"] / repo_info["owner"] / repo_info["repo"]
        return str(repo_path)
    
    def _build_clone_url(self, url: str, platform: str) -> str:
        """
        构建带token的克隆URL（用于私有仓库）
        
        Args:
            url: 原始仓库URL
            platform: 平台名称
            
        Returns:
            带认证信息的URL
        """
        if platform == "github" and self.github_token:
            # GitHub: https://token@github.com/owner/repo.git
            url = url.replace("https://", f"https://{self.github_token}@")
        elif platform == "gitlab" and self.gitlab_token:
            # GitLab: https://oauth2:token@gitlab.com/owner/repo.git
            url = url.replace("https://", f"https://oauth2:{self.gitlab_token}@")
        
        # 确保URL以.git结尾
        if not url.endswith(".git"):
            url = url + ".git"
        
        return url
    
    async def clone_repo(self, url: str, storage_path: str = None) -> Dict[str, any]:
        """
        克隆仓库到本地
        
        Args:
            url: 仓库URL
            storage_path: 存储根目录路径，默认使用初始化时的路径
            
        Returns:
            包含status和信息的字典
        """
        storage_path = storage_path or self.storage_path
        
        # 检查URL是否有效
        if not await self.is_valid_url(url):
            return {"status": "error", "message": "无效的仓库URL"}
        
        # 检查仓库是否已存在
        if self.repo_exists(url, storage_path):
            repo_path = self.get_repo_path(url, storage_path)
            return {"status": "exists", "message": "仓库已存在", "path": repo_path}
        
        # 获取仓库信息
        repo_info = self.parse_repo_info(url)
        if not repo_info:
            return {"status": "error", "message": "无法解析仓库信息"}
        
        # 构建目标路径
        repo_path = Path(self.get_repo_path(url, storage_path))
        repo_path.parent.mkdir(parents=True, exist_ok=True)
        
        # 构建克隆URL（带token）
        clone_url = self._build_clone_url(url, repo_info["platform"])
        
        try:
            # 执行git clone
            process = await asyncio.create_subprocess_exec(
                "git", "clone", clone_url, str(repo_path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            stdout, stderr = await process.communicate()
            
            if process.returncode == 0:
                return {
                    "status": "success",
                    "message": "仓库克隆成功",
                    "path": str(repo_path),
                    "repo_info": repo_info
                }
            else:
                return {
                    "status": "error",
                    "message": f"克隆失败: {stderr.decode()}"
                }
        
        except Exception as e:
            return {"status": "error", "message": f"克隆异常: {str(e)}"}
    
    async def update_repo(self, url: str, storage_path: str = None) -> Dict[str, any]:
        """
        更新本地仓库（git pull）
        
        Args:
            url: 仓库URL
            storage_path: 存储根目录路径，默认使用初始化时的路径
            
        Returns:
            包含status和信息的字典
        """
        storage_path = storage_path or self.storage_path
        
        if not self.repo_exists(url, storage_path):
            return {"status": "error", "message": "仓库不存在"}
        
        repo_path = self.get_repo_path(url, storage_path)
        
        try:
            process = await asyncio.create_subprocess_exec(
                "git", "pull",
                cwd=repo_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            stdout, stderr = await process.communicate()
            
            if process.returncode == 0:
                return {
                    "status": "success",
                    "message": "仓库更新成功",
                    "output": stdout.decode()
                }
            else:
                return {
                    "status": "error",
                    "message": f"更新失败: {stderr.decode()}"
                }
        
        except Exception as e:
            return {"status": "error", "message": f"更新异常: {str(e)}"}
    
    async def get_repo_tree(self, url: str, branch: str = None) -> Dict:
        """
        获取仓库指定分支的文件树
        
        Args:
            url: 仓库URL
            branch: 分支名，不传则使用默认分支
            
        Returns:
            包含文件树的字典，失败返回错误信息
        """
        repo_info = self.parse_repo_info(url)
        if not repo_info:
            return {"error": "无法解析仓库信息"}
        
        # 如果未指定分支，获取默认分支
        if not branch:
            full_info = await self.get_repo_info(url)
            if "error" in full_info:
                return full_info
            branch = full_info.get("default_branch", "main")
        
        platform = repo_info["platform"]
        owner = repo_info["owner"]
        repo = repo_info["repo"]
        host = repo_info["host"]
        
        try:
            if platform == "github":
                return await self._get_github_tree(owner, repo, branch, host)
            elif platform == "gitlab":
                return await self._get_gitlab_tree(owner, repo, branch, host)
        except Exception as e:
            return {"error": str(e)}
        
        return {"error": "不支持的平台"}
    
    async def _get_github_tree(self, owner: str, repo: str, branch: str, host: str) -> Dict:
        """获取GitHub仓库文件树"""
        # 构建API URL
        api_host = f"api.{host}" if host == "github.com" else f"{host}/api/v3"
        url = f"https://{api_host}/repos/{owner}/{repo}/git/trees/{branch}?recursive=1"
        headers = {}
        if self.github_token:
            headers["Authorization"] = f"token {self.github_token}"
        
        response = await self.client.get(url, headers=headers)
        
        if response.status_code == 200:
            data = response.json()
            return {
                "platform": "github",
                "branch": branch,
                "tree": [
                    {
                        "path": item["path"],
                        "type": item["type"],  # blob(文件) 或 tree(目录)
                        "size": item.get("size"),
                        "sha": item["sha"]
                    }
                    for item in data.get("tree", [])
                ]
            }
        else:
            return {"error": f"GitHub API错误: {response.status_code}"}
    
    async def _get_gitlab_tree(self, owner: str, repo: str, branch: str, host: str) -> Dict:
        """获取GitLab仓库文件树"""
        project_path = f"{owner}/{repo}"
        url = f"https://{host}/api/v4/projects/{project_path.replace('/', '%2F')}/repository/tree"
        params = {"recursive": "true", "ref": branch, "per_page": 100}
        headers = {}
        if self.gitlab_token:
            headers["PRIVATE-TOKEN"] = self.gitlab_token
        
        response = await self.client.get(url, headers=headers, params=params)
        
        if response.status_code == 200:
            data = response.json()
            return {
                "platform": "gitlab",
                "branch": branch,
                "tree": [
                    {
                        "path": item["path"],
                        "type": item["type"],  # blob(文件) 或 tree(目录)
                        "name": item["name"],
                        "id": item["id"]
                    }
                    for item in data
                ]
            }
        else:
            return {"error": f"GitLab API错误: {response.status_code}"}
    
    async def close(self):
        """关闭HTTP客户端"""
        await self.client.aclose()


# 全局实例
repo_manager = RepoManager()