# -*- coding : UTF-8 -*-

"""
deepwiki-research：
    一个支持高性能、分析更精准的wiki
    1. 需要支持RAG向量化，支持代码向量化 + AST获取与向量化 - 使用Chroma持久化 & 作为查询引擎
    2. 支持生成的wiki缓存
    3. 支持wiki编辑，支持对话后借助对话编辑，编辑过程中不可以影响读取，编辑过程需要防止并发，不可以重新生成或读取
    4. 支持多worker的log写入
    5. 支持不同分支的读取
    6. 支持高性能刷新,每次更新后，都可以根据git动态读取需要更新的向量块，只更新对应部分（但是AST怎么只更新这一块？ - 基于此需要维护一份代码-向量的索引）
    7. 支持更多用户对话唯一id
    8. 通过目录、readme等初步评估，然后思考需要阅读的文件，形成基础的架构，再分析，RAG变为可选（同时了解是否可以支持AST embedding）
    9. embedding可以使用python绑定antlr / python绑定tree-sitter https://github.com/tree-sitter/py-tree-sitter
"""






import asyncio
import uvicorn
from backend.api import app

async def main():
    uvicorn.run(app="backend.api:app",
                host="0.0.0.0",
                port=8001,
                reload=True)

if __name__ == "__main__":
    asyncio.run(main())


"""
为什么需要一个新的：
    1. 原版架构不合理，前端控制生成
    2. 原版embedding性能极差，且效果存疑
    3. 原版代码不规范，FASTAPI、STARLETTE 混用
"""