/**
 * useSpeech —— 浏览器录音 Composable
 * 使用 MediaRecorder API 录制音频 → 生成 Blob → 上传后端
 */
import { ref } from 'vue'
import { ElMessage } from 'element-plus'

export function useSpeech() {
  const isRecording = ref(false)
  const mediaRecorder = ref<MediaRecorder | null>(null)
  const audioChunks = ref<Blob[]>([])
  const recordedBlob = ref<Blob | null>(null)
  const recordDuration = ref(0)
  const recordMimeType = ref('audio/webm')  // 实际使用的录制格式
  let timerInterval: ReturnType<typeof setInterval> | null = null

  /** 开始录音 */
  async function startRecording() {
    try {
      // 检查浏览器兼容性
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        ElMessage.error('当前浏览器不支持麦克风。请使用最新版 Chrome/Edge，并通过 localhost 或 HTTPS 访问。')
        console.error('[useSpeech] navigator.mediaDevices 不可用，可能原因：非 localhost/HTTPS 或浏览器不支持')
        return
      }

      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })

      // 优先 WAV（Paraformer 原生支持），不支持则降级 WebM
      const mimeType = MediaRecorder.isTypeSupported('audio/wav')
        ? 'audio/wav'
        : MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
          ? 'audio/webm;codecs=opus'
          : 'audio/webm'

      mediaRecorder.value = new MediaRecorder(stream, { mimeType })
      recordMimeType.value = mimeType
      audioChunks.value = []
      recordDuration.value = 0

      mediaRecorder.value.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunks.value.push(e.data)
      }

      mediaRecorder.value.start()
      isRecording.value = true

      // 计时器
      timerInterval = setInterval(() => {
        recordDuration.value++
      }, 1000)
    } catch (err) {
      ElMessage.error('无法访问麦克风，请检查权限设置')
      console.error('Microphone access denied:', err)
    }
  }

  /** 停止录音 */
  function stopRecording(): Promise<Blob | null> {
    return new Promise((resolve) => {
      if (!mediaRecorder.value || mediaRecorder.value.state === 'inactive') {
        resolve(null)
        return
      }
      mediaRecorder.value.onstop = () => {
        // 合并两个 onstop 逻辑：创建 Blob + 释放资源 + resolve
        recordedBlob.value = new Blob(audioChunks.value, { type: recordMimeType.value })
        // 释放麦克风
        if (mediaRecorder.value?.stream) {
          mediaRecorder.value.stream.getTracks().forEach((t: MediaStreamTrack) => t.stop())
        }
        if (timerInterval) clearInterval(timerInterval)
        resolve(recordedBlob.value)
      }
      mediaRecorder.value.stop()
      isRecording.value = false
    })
  }

  /** 格式化录音时长 */
  function formatDuration(seconds: number): string {
    const m = Math.floor(seconds / 60)
    const s = seconds % 60
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`
  }

  /** 重置 */
  function reset() {
    recordedBlob.value = null
    recordDuration.value = 0
    isRecording.value = false
  }

  return {
    isRecording, recordedBlob, recordDuration,
    startRecording, stopRecording, formatDuration, reset,
  }
}
