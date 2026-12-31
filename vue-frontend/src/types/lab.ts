/** 实验平台类型 */
export type LabPlatform = 'pt' | 'ensp'

/** 拓扑设备 */
export interface TopologyDevice {
  name: string
  type: string
  config?: string
}

/** 拓扑连线 */
export interface TopologyLink {
  from: string
  to: string
  type?: string
}

/** 拓扑解析结果 */
export interface TopologyData {
  devices: TopologyDevice[]
  links: TopologyLink[]
  description: string
}

/** AI 实验指导 */
export interface LabGuidance {
  answer: string
  steps: string[]
  ciscoCommands: string[]
  huaweiCommands: string[]
  verification: string
  corrections?: string[]
}

/** 实验文件上传响应 */
export interface LabFileResponse {
  topology: TopologyData
  guidance: {
    answer: string
    steps: string[]
    ciscoCommands: string[]
    huaweiCommands: string[]
    verification: string
  }
  platform: LabPlatform
}
