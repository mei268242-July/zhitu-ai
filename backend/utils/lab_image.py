"""
截图多模态处理
将实验截图转为 base64 编码，传给 Dify 工作流4 进行视觉分析
"""
import base64
import io
from PIL import Image


def image_to_base64(image_input, max_size: tuple = (1280, 720)) -> str:
    """
    将截图转换为 base64 编码（多模态输入格式）

    Args:
        image_input: 文件路径（str）或 二进制数据（bytes）
        max_size: 最大分辨率 (width, height)，默认1280x720

    Returns:
        base64 编码字符串
    """
    if isinstance(image_input, str):
        with open(image_input, 'rb') as f:
            image_data = f.read()
    else:
        image_data = image_input

    # 统一转换为 JPEG 并压缩，既减少传输体积，也确保多模态模型能识别格式
    img = Image.open(io.BytesIO(image_data))
    # RGBA / P 等模式需先转 RGB，否则 JPEG 保存会失败
    if img.mode in ("RGBA", "P", "LA", "L"):
        img = img.convert("RGB")
    if img.width > max_size[0] or img.height > max_size[1]:
        img.thumbnail(max_size, Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=80)
    image_data = buf.getvalue()

    return base64.b64encode(image_data).decode('utf-8')
