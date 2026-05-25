"""视频生成 API 适配器集合"""
from apis.video_gen.happyhorse import generate as happyhorse_generate
from apis.video_gen.kling import generate as kling_generate
from apis.video_gen.vidu import generate as vidu_generate
from apis.video_gen.hailuo import generate as hailuo_generate
from apis.video_gen.seedance import generate as seedance_generate
from apis.video_gen.dreamina_cli import generate as dreamina_generate
from apis.video_gen.ltx_local import generate as ltx_local_generate
from apis.video_gen.cogvideox_local import generate as cogvideox_local_generate

GENERATORS = {
    "happyhorse": happyhorse_generate,
    "kling": kling_generate,
    "vidu": vidu_generate,
    "hailuo": hailuo_generate,
    "seedance": seedance_generate,
    "dreamina": dreamina_generate,
    "ltx_local": ltx_local_generate,
    "cogvideox_local": cogvideox_local_generate,
}
