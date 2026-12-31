# 实验指导 Dify 工作流④ 设计说明

> 本文件供 C（实验分析）参考，用于把当前千问直连方案迁移到 Dify 工作流④。
> 当前后端已实现 `LAB_AI_ENGINE=dify` 切换开关，只需在 Dify 后台配置好工作流并填入 `DIFY_LAB_KEY` 即可生效。

---

## 1. 工作流定位

- **编号**：工作流④
- **名称**：实验指导（Lab Guidance）
- **对应后端函数**：`dify_client.get_lab_guidance()`
- **当前降级方案**：`qwen_client.get_lab_guidance()` + `routes/lab.py` 本地视觉调用
- **适用场景**：
  - 上传 `.pkt/.pka/.topo` 后生成实验指导
  - 上传实验截图后做结构化分析
  - 语音/文字实验提问

---

## 2. 输入变量（Inputs）

| 变量名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| `topology_description` | string | 是 | 拓扑描述文本。文件上传时由 `utils/lab_parser.py` 生成；文字/语音提问时可传空或简短上下文。 |
| `question` | string | 是 | 学生问题，例如"请分析这个拓扑结构并给出实验指导"。 |
| `platform` | string | 是 | 平台标识：`pt`（Cisco Packet Tracer）或 `ensp`（华为 eNSP）。 |
| `image_base64` | string | 否 | 截图的 base64 编码。截图分析时传入，文件/文字提问时为空。 |

### 2.1 后端传入示例

```json
{
  "inputs": {
    "topology_description": "【实验目的推断】本实验为《VLAN 划分实验》...",
    "question": "请分析这个拓扑结构并给出实验指导",
    "platform": "pt",
    "image_base64": ""
  },
  "response_mode": "blocking",
  "user": "a10-backend-server"
}
```

---

## 3. 输出字段（Outputs）

Dify 工作流最终节点需要返回以下字段（字段名固定，后端会直接读取）：

| 字段名 | 类型 | 说明 |
|--------|------|------|
| `answer` | string | 整体分析回答，2-4 句话概括拓扑与问题。 |
| `steps` | array[string] | 分步操作说明。 |
| `cisco_commands` | array[string] | Cisco / Packet Tracer 命令列表。 |
| `huawei_commands` | array[string] | 华为 eNSP 命令列表。 |
| `verification` | string | 验证配置是否成功的命令（如 `ping 192.168.1.2`）。 |
| `corrections` | array[string] | 截图/配置错误时的修正建议；无错误可为空数组。 |

### 3.1 输出示例

```json
{
  "answer": "该拓扑包含 2 台路由器和 2 台交换机，疑似 OSPF 单区域路由实验。当前 R1 与 R2 的互联接口已配置 IP，但 OSPF 进程尚未建立邻居关系。",
  "steps": [
    "步骤1：在 R1 进入全局配置模式，创建 OSPF 进程 1",
    "步骤2：在 R1 的互联接口所在网络发布 192.168.12.0/24",
    "步骤3：在 R2 重复上述配置，确保区域号一致",
    "步骤4：使用 show ip ospf neighbor 查看邻居状态"
  ],
  "cisco_commands": [
    "R1(config)# router ospf 1",
    "R1(config-router)# network 192.168.12.0 0.0.0.255 area 0",
    "R2(config)# router ospf 1",
    "R2(config-router)# network 192.168.12.0 0.0.0.255 area 0"
  ],
  "huawei_commands": [
    "[R1] ospf 1",
    "[R1-ospf-1] area 0",
    "[R1-ospf-1-area-0.0.0.0] network 192.168.12.0 0.0.0.255",
    "[R2] ospf 1",
    "[R2-ospf-1] area 0",
    "[R2-ospf-1-area-0.0.0.0] network 192.168.12.0 0.0.0.255"
  ],
  "verification": "R1# show ip ospf neighbor\n或\n<R1> display ospf peer",
  "corrections": []
}
```

---

## 4. Dify 内部节点建议

### 4.1 开始节点

定义 4 个输入变量：`topology_description`、`question`、`platform`、`image_base64`。

### 4.2 条件分支（可选）

- 如果 `image_base64` 非空：先走 **视觉模型节点**（qwen-vl-plus / 兼容 OpenAI 的视觉模型），再把视觉模型的文本输出与 `topology_description` 拼接。
- 如果 `image_base64` 为空：直接走 LLM 节点。

### 4.3 LLM 节点提示词模板

```text
你是计算机网络实验指导专家。请根据以下信息给出实验指导。

【拓扑描述】
{{#start.topology_description}}
{{start.topology_description}}
{{/start.topology_description}}
{{^start.topology_description}}
（无拓扑文件，仅根据学生文字提问作答）
{{/start.topology_description}}

【学生问题】
{{start.question}}

【使用平台】
{{start.platform}}（pt=Cisco Packet Tracer, ensp=华为eNSP）

【要求】
1. 先分析拓扑结构与实验目的，再给出分步实验指导。
2. 每步同时给出 Cisco（PT）和 华为（eNSP）命令。
3. 给出验证命令（如 ping、show、display）。
4. 如果截图/描述中存在配置错误，在 corrections 中列出具体修正建议。

【输出格式】
严格返回以下 JSON，不要 markdown 代码块：
{
  "answer": "整体分析",
  "steps": ["步骤1...", "步骤2..."],
  "cisco_commands": ["..."],
  "huawei_commands": ["..."],
  "verification": "ping 192.168.1.2",
  "corrections": []
}
```

### 4.4 代码节点（JSON 清洗兜底）

由于大模型可能输出 markdown 代码块或少量多余文字，建议在 LLM 后加一个代码节点做清洗：

```python
import json, re

text = str(arg1)  # LLM 输出
# 去 markdown
for tag in ["```json", "```"]:
    text = text.replace(tag, "")
# 定位 JSON
start = text.find('{')
end = text.rfind('}')
if start != -1 and end != -1:
    text = text[start:end+1]
obj = json.loads(text)
# 确保字段存在
for k in ["answer", "steps", "cisco_commands", "huawei_commands", "verification", "corrections"]:
    if k not in obj:
        obj[k] = [] if k != "answer" and k != "verification" else ""
output = obj
```

### 4.5 结束节点

输出变量映射为：
- `answer` → `answer`
- `steps` → `steps`
- `cisco_commands` → `cisco_commands`
- `huawei_commands` → `huawei_commands`
- `verification` → `verification`
- `corrections` → `corrections`

---

## 5. 后端切换方式

1. 在 `.env` 或环境变量中配置：
   ```bash
   LAB_AI_ENGINE=dify
   DIFY_LAB_KEY=app-xxxxxxxxxxxxx
   DIFY_BASE_URL=https://cloud.dify.ai/v1
   ```
2. 后端启动时会读取 `LAB_AI_ENGINE`，`/api/lab/*` 接口会优先调用 `dify_client.get_lab_guidance()`。
3. 如果 Dify 调用失败（Key 错误、超时、网络问题），后端会自动降级到千问直连，并在返回中标记 `ai_fallback=true`。

---

## 6. 注意事项

1. **字段名固定**：Dify 输出字段名必须与上表完全一致（小写下划线）。
2. **数组类型**：`steps`、`cisco_commands`、`huawei_commands`、`corrections` 必须是字符串数组，不能是字符串。
3. **超时**：Dify 工作流④超时默认 30s（截图分析 60s），赛题要求问答 ≤15s，建议优化提示词与模型选择。
4. **视觉模型**：如果 Dify 工作流内不支持视觉模型，可让后端先使用 `_call_qwen_vl()` 提取截图文本，再把文本作为 `topology_description` 的一部分传入 Dify。
5. **密钥安全**：`DIFY_LAB_KEY` 只保存在后端环境变量，禁止前端直接调用 Dify。
