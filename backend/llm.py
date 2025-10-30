import os
from typing import AsyncGenerator
from openai import AsyncOpenAI
from dotenv import load_dotenv

# 加载.env文件
load_dotenv()


class LLMClient:
    def __init__(
        self,
        api_key: str = None,
        base_url: str = None,
        model: str = None
    ):
        """
        初始化LLM客户端
        
        Args:
            api_key: OpenAI API密钥，默认从环境变量OPENAI_API_KEY读取
            base_url: API基础URL，默认从环境变量OPENAI_BASE_URL读取
            model: 模型名称，默认从环境变量OPENAI_MODEL读取
        """
        self.client = AsyncOpenAI(
            api_key=api_key or os.getenv("OPENAI_API_KEY"),
            base_url=base_url or os.getenv("OPENAI_BASE_URL")
        )
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4")
    
    async def stream_chat(self, prompt: str) -> AsyncGenerator[str, None]:
        """
        流式调用LLM
        
        Args:
            prompt: 用户输入
            
        Yields:
            逐个token/chunk的内容
        """
        stream = await self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            stream=True
        )
        
        async for chunk in stream:
            if chunk.choices and len(chunk.choices) > 0:
                delta = chunk.choices[0].delta
                if delta.content:
                    yield delta.content


# 全局实例（从.env文件自动加载配置）
llm_client = LLMClient()

