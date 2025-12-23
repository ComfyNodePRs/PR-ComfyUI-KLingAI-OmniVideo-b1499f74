import base64
import os
import subprocess
import time
from fractions import Fraction
from io import BytesIO
import random

import numpy as np
import requests
import torch

import folder_paths
from .config import get_kling_settings
from .oss_utils import generate_kling_token, upload_file_to_oss

MODEL_CHOICES = ["kling-video-o1"]

def _model_default():
    settings = get_kling_settings()
    model = settings.get("model_name", MODEL_CHOICES[0])
    return model if model in MODEL_CHOICES else MODEL_CHOICES[0]

def save_temp_file(images, fps=24, prefix="temp_kling"):
    """将 ComfyUI 的 Tensor 图像保存为本地文件"""
    output_dir = folder_paths.get_temp_directory()
    os.makedirs(output_dir, exist_ok=True)
    filename = f"{prefix}_{int(time.time())}.mp4"
    output_path = os.path.join(output_dir, filename)
    
    import imageio
    
    if isinstance(images, torch.Tensor):
        images = images.cpu().numpy()
    
    images = (np.clip(images, 0, 1) * 255).astype(np.uint8)
    
    if len(images) == 1:
        filename = f"{prefix}_{int(time.time())}.png"
        output_path = os.path.join(output_dir, filename)
        imageio.imwrite(output_path, images[0])
    else:
        imageio.mimwrite(output_path, images, fps=fps, codec='libx264')
        
    return output_path


def image_to_base64(images):
    """将 ComfyUI 的单张图转为 PNG base64 字符串"""
    import imageio

    if isinstance(images, torch.Tensor):
        images = images.cpu().numpy()

    imgs = (np.clip(images, 0, 1) * 255).astype(np.uint8)
    if len(imgs) > 1:
        imgs = imgs[0:1]

    buffer = BytesIO()
    imageio.imwrite(buffer, imgs[0], format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("utf-8")


def extract_audio(video_path, target_sr=44100, channels=2):
    """提取视频音频，返回 ComfyUI AUDIO 格式；若无音频则返回 None。"""
    cmd = [
        "ffmpeg",
        "-i",
        video_path,
        "-vn",
        "-ac",
        str(channels),
        "-ar",
        str(target_sr),
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "pipe:1",
    ]
    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        if result.returncode != 0 or not result.stdout:
            return None
        audio_np = np.frombuffer(result.stdout, dtype=np.int16)
        if audio_np.size == 0:
            return None
        samples = audio_np.size // channels
        audio_np = audio_np[: samples * channels].reshape((samples, channels)).T  # [C, N]
        waveform = torch.from_numpy(audio_np.astype(np.float32) / 32768.0).unsqueeze(0)  # [B, C, N]
        return {"waveform": waveform, "sample_rate": target_sr}
    except Exception:
        return None


def get_video_fps(video_path):
    """尽量用 ffprobe 获取精确帧率，失败则回退 imageio 元数据。"""
    ffprobe_cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=r_frame_rate",
        "-of",
        "default=nw=1:nk=1",
        video_path,
    ]
    try:
        res = subprocess.run(ffprobe_cmd, capture_output=True, text=True, check=False)
        if res.returncode == 0 and res.stdout.strip():
            rate = res.stdout.strip()
            try:
                return float(Fraction(rate))
            except Exception:
                pass
    except Exception:
        pass

    # fallback to imageio meta
    try:
        import imageio
        meta = imageio.get_reader(video_path).get_meta_data() or {}
        val = meta.get("fps")
        if val:
            return float(val)
    except Exception:
        pass
    return None

class KlingClient:
    def __init__(self):
        settings = get_kling_settings()
        self.base_url = settings["base_url"]
        self.model_name = settings["model_name"]
        self.poll_interval = max(1, settings["poll_interval"])
        self.poll_timeout = settings["poll_timeout"]
        self.token = generate_kling_token()
        self.headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.token}"
        }

    def run_task(self, payload):
        payload = dict(payload)
        payload.setdefault("model_name", self.model_name)

        url = f"{self.base_url}/v1/videos/omni-video"
        print(f"🚀 Kling Payload: {payload}")
        try:
            resp = requests.post(url, headers=self.headers, json=payload, timeout=30)
            resp.raise_for_status()
            body = resp.json()
        except requests.HTTPError as exc:
            raise RuntimeError(
                f"Failed to submit Kling task: {exc} | Response: {resp.text}"
            ) from exc
        except requests.RequestException as exc:
            raise RuntimeError(f"Failed to submit Kling task: {exc}") from exc
        except ValueError as exc:
            raise RuntimeError(f"Failed to parse Kling response: {resp.text}") from exc

        if body.get("code") not in (0, "0"):
            raise RuntimeError(f"Kling task creation failed: {body}")

        data = body.get("data") or {}
        task_id = data.get("task_id")
        if not task_id:
            raise RuntimeError(f"Kling task_id missing in response: {body}")

        print(f"✅ Task ID: {task_id}")

        query_url = f"{self.base_url}/v1/videos/omni-video/{task_id}"
        start_time = time.time()
        bar_len = 20
        
        while True:
            if time.time() - start_time > self.poll_timeout:
                raise TimeoutError(f"Kling task {task_id} polling timed out after {self.poll_timeout}s.")

            time.sleep(self.poll_interval)

            try:
                r = requests.get(query_url, headers=self.headers, timeout=20)
                r.raise_for_status()
                res = r.json()
            except requests.HTTPError as exc:
                raise RuntimeError(
                    f"Kling polling failed: {exc} | Response: {r.text}"
                ) from exc
            except requests.RequestException as exc:
                raise RuntimeError(f"Kling polling failed: {exc}") from exc
            except ValueError as exc:
                raise RuntimeError(f"Kling polling parse error: {r.text}") from exc

            data = res.get("data") or {}
            status = data.get("task_status")

            if status == "succeed":
                videos = (data.get("task_result") or {}).get("videos") or []
                if not videos or "url" not in videos[0]:
                    raise RuntimeError("Kling task succeeded but no video URL found.")
                video_url = videos[0]["url"]
                print("\r" + " " * (bar_len + 20), end="\r")  # clear line
                return video_url
            elif status == "failed":
                print("\r" + " " * (bar_len + 20), end="\r")
                raise RuntimeError(f"Kling Generation Failed: {data.get('task_status_msg') or 'unknown error'}")
            
            elapsed = time.time() - start_time
            progress = min(1.0, elapsed / self.poll_timeout)
            filled = int(bar_len * progress)
            bar = "#" * filled + "-" * (bar_len - filled)
            print(f"\r[{bar}] {progress*100:4.0f}% waiting...", end="", flush=True)

def load_video_output(url):
    import imageio

    if not url:
        raise ValueError("Empty video URL received from Kling task.")
    
    temp_dir = folder_paths.get_temp_directory()
    os.makedirs(temp_dir, exist_ok=True)
    local_path = os.path.join(temp_dir, f"kling_out_{int(time.time())}.mp4")
    
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(local_path, 'wb') as f:
            for chunk in r.iter_content(chunk_size=8192):
                f.write(chunk)
                
    reader = imageio.get_reader(local_path)
    frames = []
    for frame in reader:
        frames.append(frame)
    reader.close()
    
    video_tensor = torch.from_numpy(np.array(frames)).float() / 255.0
    fps = get_video_fps(local_path) or 24.0

    audio = extract_audio(local_path)

    return (video_tensor, audio, fps)

# =========================================================
# 节点 1: Kling Omni Text2Video (文生视频)
# =========================================================
class KlingText2Video:
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "prompt": ("STRING", {"multiline": True, "default": "A cinematic shot of..."}),
                "duration": (["5", "7", "10"],),
                "aspect_ratio": (["16:9", "9:16", "1:1"],),
                "mode": (["std", "pro"], {"default": "pro"}),
                "model": (MODEL_CHOICES, {"default": _model_default()}),
                "seed": ("INT", {"default": random.randint(1, 0xffffffffffffffff), "min": 0, "max": 0xffffffffffffffff}),
            }
        }
    
    RETURN_TYPES = ("IMAGE", "AUDIO", "FLOAT")
    RETURN_NAMES = ("images", "audio", "fps")
    FUNCTION = "generate"
    CATEGORY = "KlingAI"

    def generate(self, prompt, duration, aspect_ratio, mode, model, seed):
        payload = {
            "mode": mode,
            "duration": duration,
            "aspect_ratio": aspect_ratio,
            "prompt": prompt,
            "model_name": model,
        }
        
        client = KlingClient()
        video_url = client.run_task(payload)
        return load_video_output(video_url)

# =========================================================
# 节点 2: Kling Omni Image2Video (多图参考/故事模式)
# =========================================================
class KlingImage2Video:
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "image_1": ("IMAGE",),
                "prompt": ("STRING", {"multiline": True, "default": "<<<image_1>>> is walking..."}),
                "aspect_ratio": (["16:9", "9:16", "1:1"],),
                "duration": (["5", "7", "10"],),
                "model": (MODEL_CHOICES, {"default": _model_default()}),
                "seed": ("INT", {"default": random.randint(1, 0xffffffffffffffff), "min": 0, "max": 0xffffffffffffffff}),
            },
            "optional": {
                "image_2": ("IMAGE",),
                "image_3": ("IMAGE",)

            }
        }
    
    RETURN_TYPES = ("IMAGE", "AUDIO", "FLOAT")
    RETURN_NAMES = ("images", "audio", "fps")
    FUNCTION = "generate"
    CATEGORY = "KlingAI"

    def generate(self, image_1, prompt, aspect_ratio, duration, model, seed, image_2=None, image_3=None):
        # 处理图片上传
        images_to_process = [image_1]
        if image_2 is not None: images_to_process.append(image_2)
        if image_3 is not None: images_to_process.append(image_3)
        
        image_list = []
        for img in images_to_process:
            b64 = image_to_base64(img)
            image_list.append({"image_url": b64})

        payload = {
            "mode": "pro",
            "duration": duration,
            "aspect_ratio": aspect_ratio,
            "prompt": prompt,
            "image_list": image_list,
            "model_name": model,
        }
        
        client = KlingClient()
        video_url = client.run_task(payload)
        return load_video_output(video_url)

# =========================================================
# 节点 3: Kling Omni First/End Frame (首尾帧)
# =========================================================
class KlingFirstEndFrame:
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "first_frame": ("IMAGE",),
                "prompt": ("STRING", {"multiline": True}),
                "duration": (["5", "7", "10"],),
                "model": (MODEL_CHOICES, {"default": _model_default()}),
                "seed": ("INT", {"default": random.randint(1, 0xffffffffffffffff), "min": 0, "max": 0xffffffffffffffff}),
            },
            "optional": {
                "end_frame": ("IMAGE",)
            }
        }
    
    RETURN_TYPES = ("IMAGE", "AUDIO", "FLOAT")
    RETURN_NAMES = ("images", "audio", "fps")
    FUNCTION = "generate"
    CATEGORY = "KlingAI"

    def generate(self, first_frame, prompt, duration, model, seed, end_frame=None):
        image_list = []
        
        # 1. 首帧
        image_list.append({"image_url": image_to_base64(first_frame), "type": "first_frame"})
        
        # 2. 尾帧
        if end_frame is not None:
            image_list.append({"image_url": image_to_base64(end_frame), "type": "end_frame"})

        payload = {
            "mode": "pro",
            "duration": duration,
            "prompt": prompt,
            "image_list": image_list,
            "model_name": model,
        }
        
        client = KlingClient()
        video_url = client.run_task(payload)
        return load_video_output(video_url)

# =========================================================
# 节点 4: Kling Omni Video Editing (视频编辑)
# =========================================================
class KlingVideoEdit:
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "video_frames": ("IMAGE",),
                "prompt": ("STRING", {"multiline": True, "default": "Change the clothes to red"}),
                "model": (MODEL_CHOICES, {"default": _model_default()}),
                "seed": ("INT", {"default": random.randint(1, 0xffffffffffffffff), "min": 0, "max": 0xffffffffffffffff}),
            },
            "optional": {
                "ref_image": ("IMAGE",),
                "input_fps": ("FLOAT", {"default": 24.0, "min": 1.0, "max": 60.0, "step": 1.0})
            }
        }
    
    RETURN_TYPES = ("IMAGE", "AUDIO", "FLOAT")
    RETURN_NAMES = ("images", "audio", "fps")
    FUNCTION = "generate"
    CATEGORY = "KlingAI"

    def generate(self, video_frames, prompt, model, seed, ref_image=None, input_fps=24.0):
        print("Creating temp video for upload...")
        vid_path = save_temp_file(video_frames, fps=input_fps, prefix="input_edit")
        vid_url = upload_file_to_oss(vid_path)
        
        payload = {
            "mode": "pro",
            "prompt": prompt,
            "model_name": model,
            "video_list": [{
                "video_url": vid_url,
                "refer_type": "base",
                "keep_original_sound": "yes"
            }]
        }
        
        if ref_image is not None:
            payload["image_list"] = [{"image_url": image_to_base64(ref_image)}]

        client = KlingClient()
        video_url = client.run_task(payload)
        return load_video_output(video_url)

# =========================================================
# 节点 5: Kling Omni Video Extend (视频续写/参考)
# =========================================================
class KlingVideoExtend:
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "video_frames": ("IMAGE",),
                "prompt": ("STRING", {"multiline": True, "default": "Generate the next scene"}),
                "model": (MODEL_CHOICES, {"default": _model_default()}),
                "seed": ("INT", {"default": random.randint(1, 0xffffffffffffffff), "min": 0, "max": 0xffffffffffffffff}),
            },
            "optional": {
                "input_fps": ("FLOAT", {"default": 24.0, "min": 1.0, "max": 60.0, "step": 1.0}),
            }
        }
    
    RETURN_TYPES = ("IMAGE", "AUDIO", "FLOAT")
    RETURN_NAMES = ("images", "audio", "fps")
    FUNCTION = "generate"
    CATEGORY = "KlingAI"

    def generate(self, video_frames, prompt, model, seed, input_fps=24.0):
        vid_path = save_temp_file(video_frames, fps=input_fps, prefix="input_extend")
        vid_url = upload_file_to_oss(vid_path)
        
        payload = {
            "mode": "pro",
            "prompt": prompt,
            "model_name": model,
            "video_list": [{
                "video_url": vid_url,
                "refer_type": "feature", # 关键差异：feature
                "keep_original_sound": "yes"
            }]
        }

        client = KlingClient()
        video_url = client.run_task(payload)
        return load_video_output(video_url)
