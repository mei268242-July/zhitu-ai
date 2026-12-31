"""
语音转文字（V2 增强版）

支持多引擎切换，国内可用：
- local（默认）：本地 Whisper，首次加载需要下载模型
- aliyun：阿里云 DashScope Paraformer，复用千问 API Key，国内直连
- openai：OpenAI Whisper API（需代理 + 有效 Key）

降级策略：主引擎失败 → 自动降级备选引擎 → 抛出明确错误

注意：浏览器 MediaRecorder 录制的是 WebM 容器格式（即使指定 audio/wav），
     需用 ffmpeg 转为标准 WAV 后再送 ASR。
"""
import os
import time
import json
import subprocess
import tempfile
import requests
import traceback

# ── API Keys ──
DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")

# ── 引擎选择（环境变量 SPEECH_ENGINE）──
SPEECH_ENGINE = os.getenv("SPEECH_ENGINE", "local").lower().strip()

# ── 支持的音频格式 ──
SUPPORTED_FORMATS = (".wav", ".mp3", ".m4a", ".webm", ".ogg", ".flac", ".aac", ".wma")

# ── ffmpeg 路径检测（启动时自动查找）──
_FFMPEG_EXE = "ffmpeg"
for _candidate in [
    "ffmpeg",
]:
    try:
        subprocess.run([_candidate, "-version"], capture_output=True, timeout=5, check=True)
        _FFMPEG_EXE = _candidate
        break
    except Exception:
        continue


def _ensure_wav_format(file_path: str) -> str:
    """
    确保音频为 WAV 格式（16kHz, 单声道, 16-bit PCM）。
    浏览器 MediaRecorder 产出的 WebM 容器需用 ffmpeg 转换。
    如果已经是 WAV 则直接返回原路径。
    """
    ext = os.path.splitext(file_path)[1].lower()

    # 检测真正的文件头（不只是看扩展名）
    with open(file_path, "rb") as f:
        header = f.read(4)

    # WAV 文件头是 "RIFF"，WebM 文件头是 0x1A45DFA3
    is_webm = header[:4] == b'\x1a\x45\xdf\xa3'
    is_wav = header[:4] == b'RIFF'

    if is_wav and ext == '.wav':
        return file_path  # 已经是标准 WAV

    # 需要转换
    print(f"[语音] 检测到非标准格式 (ext={ext}, is_webm={is_webm}, is_wav={is_wav})，ffmpeg 转换为 WAV...")

    # 转为 16kHz 单声道 16-bit PCM WAV（ASR 最优格式）
    out_path = file_path + "_converted.wav"
    try:
        subprocess.run([
            _FFMPEG_EXE, "-y", "-i", file_path,
            "-acodec", "pcm_s16le", "-ac", "1", "-ar", "16000",
            out_path,
        ], check=True, capture_output=True, timeout=30)
        print(f"[语音] 转换完成: {os.path.getsize(out_path)} bytes")
        return out_path
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"ffmpeg 转换失败: {e.stderr.decode()[:200] if e.stderr else str(e)}")
    except FileNotFoundError:
        raise RuntimeError("未找到 ffmpeg，请先安装: winget install Gyan.FFmpeg")


def _speech_to_text_local(audio_file_path: str) -> str:
    """
    本地 Whisper 语音识别（最终兜底方案）。
    无需 API Key，无需网络，模型首次自动下载（~150MB base）。
    """
    import whisper

    # 确保是 WAV 格式
    wav_path = _ensure_wav_format(audio_file_path)

    # whisper 内部需要 ffmpeg，确保在 PATH 中
    _ensure_ffmpeg_in_path()

    print(f"[语音-本地] 加载 Whisper 模型...")
    model = whisper.load_model("base")
    print(f"[语音-本地] 开始转写...")
    result = model.transcribe(wav_path, language="zh", fp16=False)
    text = result["text"].strip()
    print(f"[语音-本地] 转写完成 ({len(text)} 字)")
    return text


def _ensure_ffmpeg_in_path():
    """确保 ffmpeg 在系统 PATH 中（whisper 内部依赖 ffmpeg）。"""
    ffmpeg_dir = os.path.dirname(_FFMPEG_EXE) if _FFMPEG_EXE != "ffmpeg" else None
    if ffmpeg_dir and ffmpeg_dir not in os.environ.get("PATH", ""):
        os.environ["PATH"] = ffmpeg_dir + os.pathsep + os.environ.get("PATH", "")


def _speech_to_text_aliyun(audio_file_path: str) -> str:
    """
    阿里云 DashScope Paraformer 语音识别（文件转写）。

    流程：
    0. 浏览器录制的 WebM → ffmpeg 转标准 WAV（16kHz 单声道）
    1. 上传文件到 DashScope → 获取 file_id
    2. 提交异步转写任务（fileid:// 协议）
    3. 轮询直到完成（最长 60 秒）
    4. 下载转写文字
    """
    from dashscope.audio.asr import Transcription
    from dashscope import Files

    if not DASHSCOPE_API_KEY or DASHSCOPE_API_KEY.startswith("sk-xxx"):
        raise RuntimeError("DASHSCOPE_API_KEY 未配置或为占位符")

    # ── 0. 转换 WebM → WAV ──
    wav_path = _ensure_wav_format(audio_file_path)
    abs_path = os.path.abspath(wav_path)
    file_name = os.path.basename(abs_path)

    # ── 1. 上传文件 ──
    print(f"[语音-阿里云] 上传文件: {file_name}")
    try:
        upload_resp = Files.upload(
            file_path=abs_path,
            purpose="file-extract",
            api_key=DASHSCOPE_API_KEY,
        )
        uploaded = upload_resp.output.get("uploaded_files", [])
        if not uploaded:
            raise RuntimeError(f"上传成功但无文件: {upload_resp.output}")
        file_id = uploaded[0]["file_id"]
        print(f"[语音-阿里云] 上传成功, file_id: {file_id}")
    except Exception as e:
        raise RuntimeError(f"文件上传失败: {e}")

    # ── 2. 提交转写任务 ──
    print(f"[语音-阿里云] 提交转写任务...")
    try:
        task = Transcription.async_call(
            model="paraformer-v2",
            file_urls=[f"fileid://{file_id}"],
            language_hints=["zh"],
            api_key=DASHSCOPE_API_KEY,
        )
        task_id = task.output.task_id
        print(f"[语音-阿里云] 任务ID: {task_id}")
    except Exception as e:
        raise RuntimeError(f"提交转写任务失败: {e}")

    # ── 3. 轮询等待 ──
    print(f"[语音-阿里云] 等待转写结果...")
    for attempt in range(30):  # 最长 60 秒
        time.sleep(2)
        try:
            result = Transcription.wait(task=task_id, api_key=DASHSCOPE_API_KEY)
        except Exception as e:
            raise RuntimeError(f"查询转写状态失败: {e}")

        status = result.output.get("task_status", result.output.task_status
            if hasattr(result.output, "task_status") else "UNKNOWN")

        if attempt % 3 == 0:
            print(f"[语音-阿里云] 状态: {status} (第{attempt + 1}次)")

        if status == "SUCCEEDED":
            # ── 4. 提取转写文字 ──
            output = result.output
            results = output.get("results", []) if isinstance(output, dict) else (
                output.results if hasattr(output, "results") else []
            )

            if not results:
                raise RuntimeError("转写成功但 results 为空")

            # 从 result[0] 中提取 transcription_url
            first_result = results[0]
            if isinstance(first_result, dict):
                sub_results = first_result.get("results", [])
                transcription_url = first_result.get("transcription_url", "")
            else:
                sub_results = getattr(first_result, "results", [])
                transcription_url = getattr(first_result, "transcription_url", "")

            # 如果有 transcription_url，下载文字
            if transcription_url:
                try:
                    trans_resp = requests.get(transcription_url, timeout=10)
                    trans_resp.raise_for_status()
                    trans_data = trans_resp.json()
                    transcripts = trans_data.get("transcripts", [])
                    if transcripts:
                        text = transcripts[0].get("text", "")
                        if text.strip():
                            print(f"[语音-阿里云] 转写完成 ({len(text)} 字)")
                            return text
                except Exception as e:
                    print(f"[语音-阿里云] 下载转写URL失败: {e}")

            # 直接从 sub_results 中提取
            for sr in sub_results:
                if isinstance(sr, dict):
                    t_url = sr.get("transcription_url", "")
                else:
                    t_url = getattr(sr, "transcription_url", "")
                if t_url:
                    try:
                        trans_resp = requests.get(t_url, timeout=10)
                        trans_resp.raise_for_status()
                        trans_data = trans_resp.json()
                        transcripts = trans_data.get("transcripts", [])
                        if transcripts:
                            text = transcripts[0].get("text", "")
                            if text.strip():
                                print(f"[语音-阿里云] 转写完成 ({len(text)} 字)")
                                return text
                    except Exception as e:
                        print(f"[语音-阿里云] 下载sub转录失败: {e}")

            raise RuntimeError(f"无法提取转写文字，results: {json.dumps(results, ensure_ascii=False)[:300]}")

        elif status == "FAILED":
            code = (
                result.output.get("code", "未知") if isinstance(result.output, dict)
                else getattr(result.output, "code", "未知")
            )
            raise RuntimeError(f"转写任务失败 (code={code})")

    raise RuntimeError("转写任务超时（60秒）")


def _speech_to_text_openai(audio_file_path: str) -> str:
    """
    OpenAI Whisper API 语音识别（备选方案）。
    需要有效 OPENAI_API_KEY + 网络代理。
    """
    from openai import OpenAI

    if not OPENAI_API_KEY or OPENAI_API_KEY.startswith("sk-xxx"):
        raise RuntimeError("OPENAI_API_KEY 未配置或为占位符")

    client = OpenAI(api_key=OPENAI_API_KEY)

    with open(audio_file_path, "rb") as f:
        transcript = client.audio.transcriptions.create(
            model="whisper-1",
            file=f,
            language="zh",
        )
    return transcript.text


def speech_to_text(audio_file_path: str) -> str:
    """
    语音转文字（统一入口）。

    引擎选择（环境变量 SPEECH_ENGINE）：
    - local（默认）：本地 Whisper，首次加载需要下载模型
- aliyun：阿里云 Paraformer，国内可用，复用千问 Key
    - openai：OpenAI Whisper，需代理

    主引擎失败时自动降级到备选引擎。

    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 不支持的音频格式
        RuntimeError: 所有引擎均失败
    """
    # 文件存在性检查
    if not os.path.exists(audio_file_path):
        raise FileNotFoundError(f"音频文件不存在: {audio_file_path}")

    # 格式检查
    ext = os.path.splitext(audio_file_path)[1].lower()
    if ext not in SUPPORTED_FORMATS:
        raise ValueError(
            f"不支持的音频格式 '{ext}'，支持: {', '.join(SUPPORTED_FORMATS)}"
        )

    errors = []
    primary = SPEECH_ENGINE
    fallback = "openai" if primary == "aliyun" else "aliyun"

    # 主引擎
    func_map = {"aliyun": _speech_to_text_aliyun, "openai": _speech_to_text_openai, "local": _speech_to_text_local}
    primary_func = func_map.get(primary)
    fallback_func = func_map.get(fallback)

    if primary_func:
        try:
            print(f"[语音] 主引擎 {primary} 开始转写...")
            text = primary_func(audio_file_path)
            print(f"[语音] 转写成功 ({len(text)} 字)")
            return text
        except Exception as e:
            msg = f"{primary}: {e}"
            print(f"[语音] 主引擎失败: {msg}")
            traceback.print_exc()
            errors.append(msg)

    # 备选引擎
    if fallback_func:
        try:
            print(f"[语音] 降级到备选引擎 {fallback}...")
            text = fallback_func(audio_file_path)
            print(f"[语音] 备选引擎转写成功 ({len(text)} 字)")
            return text
        except Exception as e:
            msg = f"{fallback}: {e}"
            print(f"[语音] 备选引擎也失败: {msg}")
            errors.append(msg)

    # 最终兜底：本地 Whisper
    if primary != "local" and fallback != "local":
        try:
            print(f"[语音] 最终降级到本地 Whisper...")
            text = _speech_to_text_local(audio_file_path)
            print(f"[语音] 本地 Whisper 转写成功 ({len(text)} 字)")
            return text
        except Exception as e:
            msg = f"local: {e}"
            print(f"[语音] 本地 Whisper 也失败: {msg}")
            errors.append(msg)

    raise RuntimeError(
        f"语音转写失败（主={primary}, 备={fallback}）。"
        + f" | ".join(errors)
        + " | 请检查 API Key 和网络连接。"
    )
