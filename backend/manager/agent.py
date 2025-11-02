"""
Wiki生成Agent - Reason-Action模式

1. 读取项目目录，根据目录划分模块 + 模块对应的文件
2. 选择性读取各模块核心文件，确保理解正确，生成对于项目的整体总结，以及各个模块的粗略总结
3. 分模块开始生成wiki，启动多个LLM，把前序整体的整体总结和粗略总结 + 模块对应文件列表作为上下文，开始读取模块全量核心文件 + 部分，基于prompt生成文件
4. 整体返回生成的wiki

整个过程为异步生成，同时在api.py中提供一个查询进度的接口
"""

import asyncio
import os
from pathlib import Path
from typing import Dict, List, Optional, Set, Any
from enum import Enum
import json
from dataclasses import dataclass
import jinja2
import re
import asyncio

from backend.llm import llm_client
from backend.manager.repo_manager import repo_manager


class TaskStatus(Enum):
    """任务状态枚举"""
    PENDING = "pending"
    ANALYZING = "analyzing"
    GENERATING = "generating"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class ModuleInfo:
    """模块信息"""
    name: str
    path: str
    files: List[str]
    core_files: List[str]
    summary: str = ""
    wiki_content: str = ""


@dataclass
class WikiTask:
    """Wiki生成任务"""
    task_id: str
    repo_url: str
    repo_path: str
    status: TaskStatus
    modules: List[ModuleInfo]
    project_summary: str = ""
    progress: float = 0.0
    error: Optional[str] = None


class WikiAgent:
    """Wiki生成Agent"""
    
    def __init__(self):
        self.tasks: Dict[str, WikiTask] = {}
    
    async def create_wiki_task(self, repo_url: str) -> str:
        """创建新的wiki生成任务"""
        import uuid
        
        task_id = str(uuid.uuid4())
        
        # 获取或克隆仓库
        if repo_manager.repo_exists(repo_url):
            result = await repo_manager.update_repo(repo_url)
        else:
            result = await repo_manager.clone_repo(repo_url)
        
        if result["status"] != "success":
            raise Exception(f"仓库处理失败: {result.get('message', '未知错误')}")
        
        repo_path = result.get("path", "")
        
        task = WikiTask(
            task_id=task_id,
            repo_url=repo_url,
            repo_path=repo_path,
            status=TaskStatus.PENDING,
            modules=[]
        )
        
        self.tasks[task_id] = task
        
        # 异步启动任务处理
        asyncio.create_task(self._process_wiki_task(task_id))
        
        return task_id
    
    async def _process_wiki_task(self, task_id: str):
        """处理wiki生成任务"""
        task = self.tasks[task_id]
        
        try:
            # 1. 分析项目结构
            task.status = TaskStatus.ANALYZING
            task.progress = 0.1
            
            modules = await self._analyze_project_structure(task.repo_path)
            task.modules = modules
            task.progress = 0.3
            
            # 2. 生成项目整体总结
            project_summary = await self._generate_project_summary(task.repo_path, modules)
            task.project_summary = project_summary
            task.progress = 0.5
            
            # 3. 生成模块wiki
            task.status = TaskStatus.GENERATING
            await self._generate_module_wikis(task)
            task.progress = 1.0
            
            # 4. 任务完成
            task.status = TaskStatus.COMPLETED
            
        except Exception as e:
            task.status = TaskStatus.FAILED
            task.error = str(e)
    
    async def _analyze_project_structure(self, repo_path: str) -> List[ModuleInfo]:
        """分析项目结构，划分模块"""
        modules = []
        repo_dir = Path(repo_path)
        
        # 识别主要模块目录
        module_dirs = self._identify_module_directories(repo_dir)
        
        for module_name, module_path in module_dirs.items():
            # 获取模块下的所有文件
            all_files = self._get_all_files(module_path)
            
            # 创建模块信息（暂时不识别核心文件）
            module = ModuleInfo(
                name=module_name,
                path=str(module_path.relative_to(repo_dir)),
                files=all_files,
                core_files=[]  # 稍后通过LLM智能识别
            )
            modules.append(module)
        
        # 使用LLM智能识别核心文件（重试机制已内置）
        modules = await self._identify_core_files_with_llm(repo_path, modules)
        
        return modules
    
    def _identify_module_directories(self, repo_dir: Path) -> Dict[str, Path]:
        """识别项目中的模块目录"""
        modules = {}
        
        # 常见的模块目录模式
        common_module_patterns = [
            'src', 'lib', 'backend', 'frontend', 'api', 'services',
            'models', 'controllers', 'utils', 'config', 'tests'
        ]
        
        for pattern in common_module_patterns:
            pattern_path = repo_dir / pattern
            if pattern_path.exists() and pattern_path.is_dir():
                modules[pattern] = pattern_path
        
        # 如果没有找到常见模块，使用顶级目录作为模块
        if not modules:
            for item in repo_dir.iterdir():
                if item.is_dir() and not item.name.startswith('.'):
                    modules[item.name] = item
        
        return modules
    
    def _get_all_files(self, directory: Path) -> List[str]:
        """获取目录下的所有文件路径"""
        files = []
        for item in directory.rglob('*'):
            if item.is_file() and not item.name.startswith('.'):
                # 转换为相对于模块目录的路径
                rel_path = item.relative_to(directory)
                files.append(str(rel_path))
        return files
    
    async def _identify_core_files_with_llm(self, repo_path: str, modules: List[ModuleInfo]) -> List[ModuleInfo]:
        """使用LLM智能识别核心文件"""
        
        # 创建Jinja2环境
        env = jinja2.Environment(loader=jinja2.FileSystemLoader('backend/prompt'))
        template = env.get_template('CORE_FILE_ANALYSIS_PROMPT.j2')
        
        prompt = template.render(
            repo_path=repo_path,
            modules=modules
        )
        
        max_retries = 3
        retry_delay = 2  # 秒
        
        for attempt in range(max_retries):
            try:
                # 调用LLM进行分析
                response = ""
                async for chunk in llm_client.stream_chat(prompt):
                    response += chunk
                
                # 解析LLM返回的JSON结果
                json_match = re.search(r'\{.*\}', response, re.DOTALL)
                if json_match:
                    analysis_result = json.loads(json_match.group())
                    
                    # 验证分析结果格式
                    if 'modules' not in analysis_result:
                        raise ValueError("LLM返回结果缺少'modules'字段")
                    
                    # 更新模块的核心文件列表
                    for module_data in analysis_result.get('modules', []):
                        module_name = module_data['name']
                        core_files = module_data['core_files']
                        
                        # 验证核心文件列表格式
                        if not isinstance(core_files, list):
                            raise ValueError(f"模块{module_name}的核心文件格式错误")
                        
                        # 找到对应的模块并更新
                        module_found = False
                        for module in modules:
                            if module.name == module_name:
                                module.core_files = core_files
                                module_found = True
                                break
                        
                        if not module_found:
                            raise ValueError(f"LLM返回了未知模块: {module_name}")
                else:
                    raise ValueError("LLM返回结果不是有效的JSON格式")
                
                # 验证至少有一个模块有核心文件
                if not any(module.core_files for module in modules):
                    raise ValueError("LLM分析结果中没有识别到任何核心文件")
                
                return modules
                
            except Exception as e:
                print(f"LLM核心文件分析第{attempt + 1}次尝试失败: {e}")
                
                # 如果是最后一次尝试，抛出异常
                if attempt == max_retries - 1:
                    raise Exception(f"LLM核心文件分析失败，已重试{max_retries}次: {str(e)}")
                
                # 等待一段时间后重试
                await asyncio.sleep(retry_delay * (attempt + 1))  # 指数退避

    async def _generate_project_summary(self, repo_path: str, modules: List[ModuleInfo]) -> str:
        """生成项目整体总结"""
        # 读取项目核心文件内容
        core_files_content = {}
        
        for module in modules:
            for core_file in module.core_files[:5]:  # 每个模块最多读取5个核心文件
                file_path = Path(repo_path) / core_file
                if file_path.exists():
                    try:
                        content = file_path.read_text(encoding='utf-8', errors='ignore')
                        core_files_content[core_file] = content[:2000]  # 限制内容长度
                    except:
                        pass
        
        # 构建提示词
        prompt = f"""
请分析以下代码仓库的结构和内容，生成项目的整体总结：

项目结构：
{json.dumps([{'name': m.name, 'path': m.path, 'core_files': m.core_files} for m in modules], indent=2, ensure_ascii=False)}

核心文件内容：
{json.dumps(core_files_content, indent=2, ensure_ascii=False)}

请提供：
1. 项目的主要功能和用途
2. 技术栈和架构概述
3. 模块之间的关系
4. 项目的亮点和特色

请用中文回答，内容简洁明了。
"""
        
        try:
            response = ""
            async for chunk in llm_client.stream_chat(prompt):
                response += chunk
            return response
        except Exception as e:
            return f"生成项目总结时出错: {str(e)}"
    
    async def _generate_module_wikis(self, task: WikiTask):
        """并行生成各个模块的wiki"""
        tasks = []
        
        for i, module in enumerate(task.modules):
            # 为每个模块创建生成任务
            task_coro = self._generate_single_module_wiki(
                task.repo_path, module, task.project_summary, task.modules
            )
            tasks.append(task_coro)
        
        # 并行执行所有模块的wiki生成
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # 更新模块内容
        for i, (module, result) in enumerate(zip(task.modules, results)):
            if isinstance(result, Exception):
                module.wiki_content = f"生成wiki时出错: {str(result)}"
            else:
                module.wiki_content = result
            
            # 更新进度
            task.progress = 0.5 + (i + 1) / len(task.modules) * 0.5
    
    async def _generate_single_module_wiki(self, repo_path: str, module: ModuleInfo, 
                                         project_summary: str, all_modules: List[ModuleInfo]) -> str:
        """生成单个模块的wiki"""
        # 读取模块的核心文件内容
        module_files_content = {}
        
        for core_file in module.core_files:
            # 构建完整的文件路径
            file_path = Path(repo_path) / module.path / core_file
            if file_path.exists():
                try:
                    content = file_path.read_text(encoding='utf-8', errors='ignore')
                    module_files_content[core_file] = content[:3000]  # 限制内容长度
                except:
                    pass
        
        # 构建提示词
        prompt = f"""
基于以下信息，为模块 {module.name} 生成详细的wiki文档：

项目整体总结：
{project_summary}

模块信息：
- 模块名称: {module.name}
- 模块路径: {module.path}
- 核心文件: {module.core_files}

相关模块：
{[m.name for m in all_modules if m.name != module.name]}

模块文件内容：
{json.dumps(module_files_content, indent=2, ensure_ascii=False)}

请提供：
1. 模块的功能和职责
2. 核心类和函数的说明
3. 使用方法和示例
4. 与其他模块的交互关系
5. 注意事项和最佳实践

请用中文回答，内容详细且结构清晰。
"""
        
        try:
            response = ""
            async for chunk in llm_client.stream_chat(prompt):
                response += chunk
            return response
        except Exception as e:
            return f"生成模块wiki时出错: {str(e)}"
    
    def get_task_status(self, task_id: str) -> Optional[Dict[str, Any]]:
        """获取任务状态"""
        if task_id not in self.tasks:
            return None
        
        task = self.tasks[task_id]
        
        return {
            "task_id": task.task_id,
            "status": task.status.value,
            "progress": task.progress,
            "error": task.error,
            "modules": [{"name": m.name, "path": m.path} for m in task.modules],
            "project_summary": task.project_summary if task.status == TaskStatus.COMPLETED else ""
        }
    
    def get_wiki_result(self, task_id: str) -> Optional[Dict[str, Any]]:
        """获取wiki生成结果"""
        if task_id not in self.tasks:
            return None
        
        task = self.tasks[task_id]
        
        if task.status != TaskStatus.COMPLETED:
            return None
        
        return {
            "task_id": task_id,
            "repo_url": task.repo_url,
            "project_summary": task.project_summary,
            "modules": [
                {
                    "name": module.name,
                    "path": module.path,
                    "summary": module.summary,
                    "wiki_content": module.wiki_content
                }
                for module in task.modules
            ]
        }


# 全局实例
wiki_agent = WikiAgent()