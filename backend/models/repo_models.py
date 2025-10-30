from typing import Optional

from pydantic import BaseModel

class RepoInfo(BaseModel):
    owner: str
    repo_name: str
    type: float # github or gitlab
    access_token: Optional[str] = None # 私有仓库需要
    local_path: Optional[str] = None
    url: Optional[str] = None

