from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
import asyncio

from backend.manager.repo_manager import repo_manager
from backend.manager.websocket_connect_manager import ConnectionManager
from backend.manager.agent import wiki_agent
from backend.llm import llm_client
from backend.models.repo_models import RepoInfo

app = FastAPI()
manager = ConnectionManager()

async def call_llm_streaming(prompt: str, client_id: str):
    """调用LLM并流式返回结果"""
    try:
        async for chunk in llm_client.stream_chat(prompt):
            await manager.send_message({"type": "llm_chunk", "content": chunk}, client_id)
        await manager.send_message({"type": "llm_done"}, client_id)
    except Exception as e:
        await manager.send_message({"type": "llm_error", "error": str(e)}, client_id)


@app.websocket("/ws/chat/{client_id}")
async def websocket_endpoint(websocket: WebSocket, client_id: str):
    await manager.connect(websocket, client_id)
    
    try:
        while True:
            try:
                data = await asyncio.wait_for(websocket.receive_json(), timeout=30.0)
                
                # 处理不同类型的消息
                msg_type = data.get("type")
                
                if msg_type == "chat":
                    # 用户发送聊天消息，调用LLM
                    prompt = data.get("message", "")
                    await manager.send_message({"type": "llm_start"}, client_id)
                    await call_llm_streaming(prompt, client_id)
                    
                elif msg_type == "ping":
                    # 客户端心跳
                    await manager.send_message({"type": "pong"}, client_id)
                    
                else:
                    # 其他消息类型
                    await manager.send_message({
                        "type": "echo",
                        "data": data
                    }, client_id)
                
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "ping"})
            except (WebSocketDisconnect, Exception):
                break
    finally:
        await manager.disconnect(client_id)

# 校验url是否有效，无效则提前拦截
@app.post("/wiki/git/check")
async def check_repo_vaild(repo: RepoInfo):
    return await repo_manager.is_valid_url(repo.url)

# 检测有效后，检测是否本地已有项目，无项目则拉取项目代码，有项目则更新最新信息
@app.post("/wiki/get_repo")
async def get_or_update_repo(repo: RepoInfo):
    """获取或更新仓库"""
    if repo_manager.repo_exists(repo.url):
        return await repo_manager.update_repo(repo.url)
    else:
        return await repo_manager.clone_repo(repo.url)


# 使用大语言模型分析repo，并且根据系统提示词生成wiki
@app.post("/wiki/create")
async def create_wiki(repo: RepoInfo):
    """使用大语言模型分析repo所有内容，并生成wiki"""
    try:
        # 创建wiki生成任务
        task_id = await wiki_agent.create_wiki_task(repo.url)
        return {"status": "success", "task_id": task_id, "message": "Wiki生成任务已创建"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建wiki任务失败: {str(e)}")


@app.get("/wiki/task/{task_id}/status")
async def get_wiki_task_status(task_id: str):
    """获取wiki生成任务状态"""
    status = wiki_agent.get_task_status(task_id)
    if not status:
        raise HTTPException(status_code=404, detail="任务不存在")
    return status


@app.get("/wiki/task/{task_id}/result")
async def get_wiki_task_result(task_id: str):
    """获取wiki生成结果"""
    result = wiki_agent.get_wiki_result(task_id)
    if not result:
        raise HTTPException(status_code=404, detail="任务不存在或未完成")
    return result
