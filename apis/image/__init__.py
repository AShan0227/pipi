"""图像生成 API (用于封面/卡片底图)"""
from apis.image.flux import generate as flux_generate
from apis.image.pollinations import generate as pollinations_generate

__all__ = ["flux_generate", "pollinations_generate"]
