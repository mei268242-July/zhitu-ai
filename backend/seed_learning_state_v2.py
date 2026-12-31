"""
学情状态造数脚本 V2（对齐「新知识点」）

背景：
  课程 1（计算机网络）的图谱知识点被重建为 [谢希仁][计算机网络][5th Ed.]_48-74（物理层）
  的 92 个新节点（node_id 形如 kg_xxxxxxxx）。旧的学情数据（study_progress / 题目 / 作答）
  仍指向已被删除的旧知识点（demo_radar_*、网络层核心功能、k1…），导致学情概览为空。

本脚本做四件事：
  1. 清理指向旧知识点的演示数据（演示题目、【班级演示】考试、过期 study_progress）
  2. 把仍然有效、且知识点名称能对应到新节点的旧题目重新打标签（node_id → 新的 kg_*）
  3. 新增一批围绕新知识点的真实题目（含选项/答案/解析），并组两套卷
  4. 为 8 名演示学生生成分层学情：知识点标记（study_progress）+ 作答（submissions）+ 错题本（wrong_book）
     —— 三者互相印证（答错的知识点标记为 learning/unfamiliar，答对的标记为 mastered）

回滚：执行 backend/db_backups/ 下 before_learning_state_seed_*.sql 即可还原。
"""
import json
import os
import random
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pymysql
from pymysql.cursors import DictCursor

try:
    from neo4j import GraphDatabase
except Exception:  # pragma: no cover
    GraphDatabase = None

COURSE_ID = 1
TEACHER_ID = 2          # 教师 123
SEED = 20260910
random.seed(SEED)

NEO4J_URI, NEO4J_AUTH = "bolt://localhost:7687", ("neo4j", "12345678")
MYSQL_CFG = dict(host="localhost", port=3306, user="root", password="123456",
                 database="a10_knowledge_graph", charset="utf8mb4", cursorclass=DictCursor)

TODAY = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)

# ============================================================
# 一、新题目内容（围绕物理层 92 个新知识点）
# 格式：(题干, 题型, 选项list或None, 答案, 解析, 难度, [知识点名称...])
# ============================================================
NEW_QUESTIONS = [
    ("在计算机网络与数据通信中，关于“信道”这一概念的正确描述是：", "choice",
     ["A. 信道就是铺设在两点之间的物理传输媒体",
      "B. 信道表示向某一个方向传送信息的媒体，一条通信电路通常包含一条发送信道和一条接收信道",
      "C. 一条信道上只能传送数字信号，不能传送模拟信号",
      "D. 信道的带宽与所传信号的最高频率无关"], "B",
     "信道强调“向某一方向传送信息”的逻辑通道，与传输媒体不是同一概念；一条通信电路往往包含发送与接收两个方向的信道。",
     "easy", ["信道", "信道基本概念"]),

    ("某数字信道的带宽为 4 kHz，信噪比为 30 dB。若按香农公式估算，该信道的极限信息传输速率约为：", "choice",
     ["A. 8 kbit/s", "B. 24 kbit/s", "C. 40 kbit/s", "D. 80 kbit/s"], "C",
     "30 dB 对应 S/N = 10^3 = 1000，C = W·log2(1+S/N) = 4k × log2(1001) ≈ 4k × 9.97 ≈ 40 kbit/s。",
     "medium", ["信道极限容量", "信噪比"]),

    ("若某信道的信噪比为 20 dB，则对应的信号功率与噪声功率之比 S/N 为：", "choice",
     ["A. 20", "B. 100", "C. 1000", "D. 10000"], "B",
     "分贝换算：10·lg(S/N) = 20 dB → lg(S/N) = 2 → S/N = 100。",
     "easy", ["信噪比"]),

    ("奈奎斯特准则指出：在带宽为 W（Hz）的理想低通信道中，最高码元传输速率为 2W 波特，超过该值就会出现严重的码间串扰。", "true_false",
     None, "T",
     "奈奎斯特准则给出理想低通信道下的码元速率上限 2W 波特；若要提高信息速率，需让每个码元携带更多比特。",
     "medium", ["信道能够通过的频率范围", "码元"]),

    ("若某数字通信系统使用 8 种不同的电压状态来表示数据，则每个码元可携带的信息量为：", "choice",
     ["A. 1 bit", "B. 2 bit", "C. 3 bit", "D. 8 bit"], "C",
     "码元携带比特数 = log2(状态数) = log2(8) = 3 bit。",
     "easy", ["码元"]),

    ("模拟信号在时间和幅度上均连续变化，数字信号在时间和幅度上均离散；语音信号经采样、量化、编码后可变为数字信号。", "true_false",
     None, "T",
     "模拟信号（连续信号）参数取值连续，数字信号（离散信号）参数取值离散；PCM 正是把模拟语音数字化的典型方法。",
     "easy", ["模拟信号", "数字信号"]),

    ("关于基带调制（基带编码），下列说法正确的是：", "choice",
     ["A. 基带调制把数字信号搬移到高频载波上，输出为模拟信号",
      "B. 基带调制只对基带信号的波形进行变换，变换后仍然是数字信号",
      "C. 基带调制必须采用调幅、调频或调相三种方式之一",
      "D. 基带调制只能在光纤中使用"], "B",
     "基带调制（如曼彻斯特编码）只改变波形，输出仍是数字基带信号；把信号搬移到载波上的过程叫带通调制。",
     "medium", ["基带调制", "基带信号"]),

    ("把数字基带信号搬移到较高频率上、使其适合在带通信道中传输的过程称为：", "choice",
     ["A. 基带调制", "B. 带通调制（载波调制）", "C. 信道复用", "D. 信源编码"], "B",
     "带通调制使用载波，把基带信号频谱搬移到较高频率，输出为模拟信号。",
     "medium", ["带通调制", "调制"]),

    ("最基本的三种带通调制方法是：", "choice",
     ["A. 调幅（AM）、调频（FM）、调相（PM）",
      "B. 采样、量化、编码",
      "C. 频分复用、时分复用、码分复用",
      "D. 曼彻斯特编码、差分曼彻斯特编码、NRZ"], "A",
     "调幅、调频、调相是三种最基本的带通调制方式，更复杂的 QAM 由调幅与调相组合而来。",
     "easy", ["调幅", "调频", "调相"]),

    ("关于正交振幅调制 QAM，下列说法正确的是：", "choice",
     ["A. QAM 只改变载波幅度，抗干扰能力与 2ASK 完全相同",
      "B. QAM 同时改变载波的幅度和相位，可在同样带宽内携带更多比特，但对信道噪声更敏感",
      "C. QAM 属于基带调制，输出仍为数字信号",
      "D. QAM 只能用于模拟电话线"], "B",
     "QAM 是幅度与相位的联合调制，频谱效率高，但星座点更密集，对信噪比要求更高。",
     "hard", ["正交振幅调制"]),

    ("ADSL 在启动时会对各子信道进行线路质量测试，并采用自适应调制技术动态决定每个子信道携带的比特数，线路条件差的子信道少带甚至不带比特。", "true_false",
     None, "T",
     "ADSL 的 DMT 子信道支持自适应调制与速率适配，这正是它能在质量参差的用户线上稳定工作的重要原因。",
     "medium", ["自适应调制", "ADSL"]),

    ("在数据通信中，“调制”的本质是：", "choice",
     ["A. 把低频基带信号变换为适合信道传输的信号",
      "B. 把模拟信号转换为数字信号",
      "C. 把并行数据转换为串行数据",
      "D. 对数据进行压缩编码"], "A",
     "调制解决的是“信号频谱与信道特性不匹配”的问题，解调是其逆过程。",
     "easy", ["调制", "通信方式与信号调制"]),

    ("发送端把数字信号转换为模拟信号、接收端再把模拟信号还原为数字信号，实现这一功能的设备通常称为：", "choice",
     ["A. 中继器", "B. 调制解调器（Modem）", "C. 交换机", "D. 集线器"], "B",
     "调制解调器完成调制（数字→模拟）与解调（模拟→数字），是早期电话线上网的核心设备。",
     "medium", ["通信方式与信号调制"]),

    ("广播电台向听众发送节目，听众只能接收而不能回传信息。这种通信方式属于：", "choice",
     ["A. 单向通信（单工）", "B. 双向交替通信（半双工）", "C. 双向同时通信（全双工）", "D. 并行通信"], "A",
     "单向通信只有一个方向的传输，没有反方向的交互。",
     "easy", ["单向通信"]),

    ("对讲机通话时，一方按下通话键说话，另一方只能收听，不能同时讲话。这种通信方式属于：", "choice",
     ["A. 单工", "B. 双向交替通信（半双工）", "C. 双向同时通信（全双工）", "D. 广播"], "B",
     "双向交替通信双方都能收发，但不能同时进行，需要轮换方向。",
     "easy", ["双向交替通信"]),

    ("电话通信中双方可以同时讲话和听话，这种通信方式属于：", "choice",
     ["A. 单工", "B. 半双工", "C. 双向同时通信（全双工）", "D. 单向广播"], "C",
     "双向同时通信需要在两个方向上都占用信道资源（如频分或回声抵消）。",
     "easy", ["双向同时通信"]),

    ("双绞线、同轴电缆和光纤属于下列哪一类传输媒体？", "choice",
     ["A. 导向传输媒体", "B. 非导向传输媒体", "C. 无线传输媒体", "D. 卫星传输媒体"], "A",
     "导向传输媒体中电磁波沿着固体介质（铜线或光纤）传播；非导向传输媒体利用自由空间传播。",
     "easy", ["传输媒体", "导向传输媒体"]),

    ("在计算机网络中，非导向传输媒体主要利用自由空间传播电磁波，常见的有无线电波、微波、红外线和________等。", "fill_blank",
     None, "激光（或可见光）",
     "非导向传输媒体包括无线电波、微波、红外线、激光/可见光等，无需敷设固体线路。",
     "easy", ["非导向传输媒体"]),

    ("关于无屏蔽双绞线 UTP 与屏蔽双绞线 STP 的比较，正确的是：", "choice",
     ["A. UTP 抗电磁干扰能力更强，价格也更高",
      "B. STP 在双绞线外增加金属屏蔽层，抗干扰能力更强，但价格更高、施工要求更严",
      "C. 两者在抗干扰性能上没有区别",
      "D. STP 只能用于广域网干线"], "B",
     "STP 靠金属屏蔽层抑制外界干扰与串扰，代价是成本、重量与接地施工要求更高。",
     "medium", ["双绞线", "无屏蔽双绞线", "屏蔽双绞线"]),

    ("同轴电缆由内导体铜芯、绝缘层、网状编织外导体屏蔽层和保护塑料外层组成，其抗干扰能力优于无屏蔽双绞线，早期广泛用于有线电视网和局域网。", "true_false",
     None, "T",
     "同轴电缆的外导体屏蔽层带来更好的抗干扰性能与更高的带宽，但成本与施工难度也更高。",
     "easy", ["同轴电缆"]),

    ("关于光纤的特点，下列说法错误的是：", "choice",
     ["A. 通信容量大、衰减小、抗电磁干扰能力强",
      "B. 重量轻、体积小，原材料（石英）资源丰富",
      "C. 光纤接续需要专用设备，光电接口成本相对较高",
      "D. 光纤的传输损耗随距离线性增长，因此只适合短距离局域网"], "D",
     "光纤恰恰以低损耗著称（如 1550 nm 窗口约 0.2 dB/km），适合长距离干线，衰减随距离按指数规律累积而非线性增长。",
     "medium", ["光缆", "光纤的特点"]),

    ("光缆由多根光纤加上加强芯、填充物和护套构成，光纤本身是非常细的石英玻璃丝，实际工程中必须成缆后才能敷设。", "true_false",
     None, "T",
     "裸纤机械强度不足，必须成缆并加加强芯、护套后才能在工程环境中使用。",
     "easy", ["光缆"]),

    ("在 HFC 网和 FTTx 接入网中，光纤通常被用作主干线路，以克服同轴电缆在长距离传输时衰减大、带宽受限的问题。", "true_false",
     None, "T",
     "光纤主干是 HFC 与 FTTx 的共同特征，用以提升容量与覆盖距离。",
     "easy", ["光纤主干", "FTTx技术"]),

    ("密集波分复用 DWDM 与普通波分复用 WDM 的主要区别在于：", "choice",
     ["A. DWDM 在同一根光纤中使用的波长间隔更小、复用波长数更多，因而需要更稳定的光源和光放大器",
      "B. DWDM 使用电缆而不是光纤",
      "C. DWDM 只能在多模光纤上使用",
      "D. DWDM 属于时分复用技术"], "A",
     "DWDM 波长间隔可小到 0.8 nm 甚至更小，单纤容量可达 Tbit/s 级，依赖 EDFA 等光放大技术。",
     "hard", ["波分复用", "密集波分复用"]),

    ("频分复用 FDM 与时分复用 TDM 的本质区别是：", "choice",
     ["A. FDM 的所有用户在同一时间占用不同的频带资源，TDM 的所有用户在不同时间占用同样的频带资源",
      "B. FDM 只用于数字信号，TDM 只用于模拟信号",
      "C. FDM 需要严格同步时钟，TDM 不需要",
      "D. FDM 一次只能复用两路信号"], "A",
     "FDM 按频率划分、TDM 按时隙划分，两者都能让多用户共享一条高速线路。",
     "easy", ["复用", "频分复用", "时分复用", "信道复用技术"]),

    ("采用复用技术的根本目的是：", "choice",
     ["A. 提高单条物理线路的信号功率",
      "B. 让多个用户共享一条高速线路，降低线路成本并提高利用率",
      "C. 减少信号的传播时延",
      "D. 避免码间串扰"], "B",
     "复用技术解决的是“高速线路容量远大于单个用户需求”的矛盾，是降低长途线路成本的关键。",
     "medium", ["信道复用技术", "复用"]),

    ("关于统计时分复用 STDM，下列说法正确的是：", "choice",
     ["A. STDM 为每个用户固定分配时隙，即使用户无数据发送也占用带宽",
      "B. STDM 按需动态分配时隙，帧中必须带有地址信息以区分各用户数据，因此帧结构与同步 TDM 不同",
      "C. STDM 的线路利用率低于同步时分复用",
      "D. STDM 只能用于光纤"], "B",
     "STDM（异步 TDM）按需分配时隙，靠地址字段识别用户，利用率高于同步 TDM，但控制更复杂。",
     "medium", ["统计时分复用", "STDM帧", "同步时分复用", "异步时分复用"]),

    ("关于码分复用 CDM（CDMA），下列说法正确的是：", "choice",
     ["A. 各用户使用互相正交（或准正交）的码片序列，可在同一时间同一频带内通信，接收端用相同码片序列做相关运算分离出本用户数据",
      "B. 各用户占用互不重叠的频带",
      "C. 各用户占用互不重叠的时隙",
      "D. 各用户必须使用不同的物理线路"], "A",
     "CDMA 靠码型区分用户，具有软容量、抗干扰、保密性好等特点，广泛用于 3G 移动通信。",
     "hard", ["码分复用"]),

    ("关于 PCM 数字传输系统的 E1 与 T1 标准，下列匹配正确的是：", "choice",
     ["A. E1 = 1.544 Mbit/s，T1 = 2.048 Mbit/s",
      "B. E1 = 2.048 Mbit/s（32 时隙 × 64 kbit/s），T1 = 1.544 Mbit/s（24 时隙 × 64 kbit/s）",
      "C. E1 与 T1 速率相同，均为 64 kbit/s",
      "D. E1 采用 24 路复用，T1 采用 32 路复用"], "B",
     "我国与欧洲采用 E1（2.048 Mbit/s，30/32 时隙），北美与日本采用 T1（1.544 Mbit/s，24 时隙）。",
     "medium", ["数字传输系统", "E1标准", "T1标准", "E1时分复用帧", "T1时分复用帧"]),

    ("一路模拟电话信号带宽为 4 kHz，若按 8 kHz 采样、每个样值 8 bit 编码，则一路电话数字化后的速率为：", "choice",
     ["A. 8 kbit/s", "B. 32 kbit/s", "C. 64 kbit/s", "D. 128 kbit/s"], "C",
     "采样率 8 kHz（> 2×4 kHz，满足采样定理），8 bit/样值 → 8k × 8 = 64 kbit/s，即一个 PCM 话路。",
     "medium", ["PCM体制", "PCM采样编码"]),

    ("关于 SONET 与 SDH，下列说法正确的是：", "choice",
     ["A. SONET 是欧洲标准，SDH 是美国标准，两者互不兼容",
      "B. SDH 在 SONET 基础上发展而来，基本速率 STM-1 = 155.52 Mbit/s，具有标准光接口和强大的网管能力",
      "C. SDH 只能传输语音，不能传输数据",
      "D. SDH 属于统计复用技术"], "B",
     "SDH/SONET 定义了标准化的速率等级与光接口，支持自愈环网与完善的 OAM，是传统传输网的核心体制。",
     "medium", ["SDH", "SONET", "SONET与SDH"]),

    ("xDSL 系列技术利用现有的________实现宽带接入，其共同特点是在同一对用户线上同时提供语音与数据业务。", "fill_blank",
     None, "电话用户线（双绞线）",
     "xDSL 复用已有的电话用户线（铜质双绞线），用频分方式把语音（4 kHz 以下）与数据（高频）分开。",
     "easy", ["宽带接入技术", "xDSL技术", "用户线"]),

    ("关于 ADSL 的下列描述中，错误的是：", "choice",
     ["A. ADSL 是非对称数字用户线，下行速率高于上行速率",
      "B. ADSL 采用 DMT 离散多音调制，把可用频带划分为大量子信道",
      "C. ADSL 使用频分或回声抵消方式实现上下行双向传输",
      "D. ADSL 必须占用整条用户线的全部频带，因此打电话时不能上网"], "D",
     "ADSL 用分离器把 4 kHz 以下留给语音、高频段用于数据，二者频分共存，可同时上网与通话。",
     "medium", ["ADSL", "ADSL2", "ADSL2+", "DMT调制技术"]),

    ("关于 HDSL、SDSL 与 VDSL 的特点，下列匹配正确的是：", "choice",
     ["A. HDSL 对称高速、通常需两对或三对线；SDSL 单对线对称；VDSL 速率很高但传输距离很短",
      "B. HDSL 速率可达 100 Mbit/s，传输距离 10 km",
      "C. SDSL 上下行速率不对称",
      "D. VDSL 传输距离可达 10 km 以上"], "A",
     "xDSL 家族普遍存在“速率越高、距离越短”的权衡：VDSL 可达数十 Mbit/s 但仅覆盖数百米至一公里左右。",
     "medium", ["HDSL", "SDSL", "VDSL"]),

    ("ADSL 接入网中，位于电信局端、负责汇聚多路 xDSL 用户线数据并转接到骨干网的设备是：", "choice",
     ["A. 调制解调器", "B. DSLAM（数字用户线接入复用器）", "C. 路由器", "D. 网桥"], "B",
     "DSLAM 是局端接入复用设备，完成 xDSL 线路的汇聚、调制解调与业务分流。",
     "medium", ["DSLAM"]),

    ("ADSL 用户端安装的分离器（Splitter）主要作用是：", "choice",
     ["A. 放大电话信号，延长传输距离",
      "B. 把 4 kHz 以下的语音信号与高频数据信号分开，避免上网与通话互相干扰",
      "C. 把模拟信号转换为数字信号",
      "D. 实现 IP 地址分配"], "B",
     "分离器（配合用户接口盒）实现语音与数据的频分隔离，是 ADSL 同时支持通话和上网的关键。",
     "easy", ["电话分离器", "用户接口盒", "用户线"]),

    ("关于 HFC 网（光纤同轴混合网），下列说法正确的是：", "choice",
     ["A. HFC 主干部分使用光纤、入户部分使用同轴电缆，通过改造放大器可实现双向传输",
      "B. HFC 是纯光纤网络",
      "C. HFC 只能单向广播，无法支持上行数据",
      "D. HFC 每个用户独享全部带宽"], "A",
     "HFC 在 CATV 网基础上把干线换成光纤，并改造为双向放大器与 Cable Modem 系统；同轴部分为共享带宽。",
     "medium", ["HFC网", "CATV网", "HFC宽带接入工程", "宽频谱与双向传输"]),

    ("FTTx 是一系列光纤接入方案的统称，其中 FTTH 表示光纤敷设到用户家庭，FTTC 表示光纤敷设到路边。", "true_false",
     None, "T",
     "FTTx 按光纤到达位置区分：FTTC（路边）、FTTB（楼）、FTTH（家庭）等，越靠近用户带宽越高。",
     "easy", ["FTTx技术", "宽带接入技术"]),

    ("物理层的主要任务是确定与传输媒体接口有关的若干特性，其核心作用是：", "choice",
     ["A. 屏蔽不同传输媒体和通信手段的差异，为数据链路层提供比特流传输服务",
      "B. 负责路由选择与拥塞控制",
      "C. 负责端到端的可靠传输",
      "D. 负责数据的加密与压缩"], "A",
     "物理层关注比特如何在各种媒体上表示与传输，对上提供透明的比特流服务。",
     "easy", ["物理层", "物理层基本概念"]),

    ("物理层“规程（procedure）”特性指的是：", "choice",
     ["A. 物理层接口的机械尺寸标准",
      "B. 利用接口传输比特流时应遵守的事件顺序与时序约定",
      "C. 传输媒体的材料标准",
      "D. 数据链路层的帧格式"], "B",
     "物理层四特性为机械、电气、功能和规程（过程）特性，规程特性规定事件发生的合法顺序。",
     "medium", ["物理层规程", "过程特性"]),

    ("在物理层接口的四个特性中，规定接口连接器形状、引脚数量与排列方式的是：", "choice",
     ["A. 机械特性", "B. 电气特性", "C. 功能特性", "D. 过程特性"], "A",
     "机械特性描述连接器的几何形状、尺寸、引脚数与排列，典型如 RJ-45、DB-9。",
     "easy", ["机械特性"]),

    ("物理层接口的电气特性规定了接口电缆各条线上的电压范围、________速率以及阻抗匹配等参数。", "fill_blank",
     None, "传输（或数据传输）",
     "电气特性规定电压范围、传输速率（波特率上限）与阻抗匹配，保证信号在接口上可靠传输。",
     "medium", ["电气特性"]),

    ("一个典型的数据通信系统可划分为源系统（发送端）、传输系统（传输网络）和目的系统（接收端）三部分，其中源系统一般包含：", "choice",
     ["A. 源点与发送器", "B. 接收器与终点", "C. 传输媒体与中继器", "D. 调制解调器与交换机"], "A",
     "源系统 = 源点（产生数据）+ 发送器（编码/调制）；目的系统 = 接收器 + 终点；中间为传输系统。",
     "medium", ["数据通信系统模型", "源系统", "发送器"]),

    ("在数据通信中，运送信息的实体是________，而数据的电气或电磁表现形式是________。", "fill_blank",
     None, "数据；信号",
     "消息是要传达的内容，数据是运送消息的实体，信号则是数据的电气或电磁表现。",
     "easy", ["消息", "数据", "信号"]),

    ("集中器可以把多路低速用户输入的数据集中后，通过一条高速线路传输出去，从而提高线路利用率。", "true_false",
     None, "T",
     "集中器利用低速用户输入存在空闲的特点做统计复用，让一条高速线路服务更多终端。",
     "easy", ["集中器", "统计时分复用"]),

    ("在 xDSL 线路维护中，线路质量评测与故障定位通常不关注下列哪一项指标？", "choice",
     ["A. 线路衰减与信噪比裕度", "B. 可达速率与误码秒", "C. 线路长度与线径", "D. 应用层 HTTP 响应状态码"], "D",
     "HTTP 状态码属于应用层现象，不是物理层线路质量的直接指标；前三项才是 xDSL 运维的关键参数。",
     "medium", ["线路质量评测与故障定位"]),

    ("关于微波接力通信，下列说法正确的是：", "choice",
     ["A. 相邻中继站之间必须视距可见，易受地形与恶劣天气影响，保密性也较差",
      "B. 微波接力不需要中继站即可实现上千公里传输",
      "C. 微波接力不受雨衰影响",
      "D. 微波接力属于导向传输媒体"], "A",
     "微波接力（地面微波）属于非导向传输媒体，需要视距中继，受地形、雨衰影响，且易被截获。",
     "medium", ["微波接力通信的缺点", "非导向传输媒体"]),

    ("在描述计算机网络体系结构时，“结点体系结构”通常指的是：", "choice",
     ["A. 单个结点内部各层功能的组织方式及其与相邻结点的接口关系",
      "B. 网络中所有路由器组成的拓扑结构",
      "C. 局域网的布线标准",
      "D. 应用层的进程通信模型"], "A",
     "结点体系结构关注端到端通信中单个结点内部如何分层组织，以及层间服务与接口的定义。",
     "medium", ["结点体系结构", "数据通信基础"]),

    ("在物理层接口的四个特性中，规定某条线上出现的某一电平的电压表示何种含义的是：", "choice",
     ["A. 机械特性", "B. 电气特性", "C. 功能特性", "D. 过程特性"], "C",
     "功能特性规定各条信号线的用途，即某一电平（如 +12 V 或 -12 V）代表何种含义。",
     "easy", ["功能特性"]),

    ("在数据通信系统模型中，传输系统（传输网络）位于源系统与目的系统之间，它可以是简单的传输线，也可以是复杂的网络系统。", "true_false",
     None, "T",
     "传输系统负责把源系统发出的信号送达目的系统，形态可简可繁。",
     "easy", ["传输系统", "数据通信系统模型"]),

    ("在数据通信系统模型中，目的系统（接收端）一般由下列哪两部分组成？", "choice",
     ["A. 源点与发送器", "B. 接收器与终点", "C. 调制器与解调器", "D. 复用器与分用器"], "B",
     "目的系统 = 接收器（把信号还原为数据）+ 终点（把数据输出给目的设备），与源系统对称。",
     "easy", ["目的系统", "数据通信系统模型"]),

    ("下列关于频分复用、时分复用与统计时分复用的说法中，正确的是：", "choice",
     ["A. 三者的共同点是让多个用户共享一条高速线路，区别在于划分资源的方式分别为频率、固定时隙与按需时隙",
      "B. 频分复用只能用于模拟信号，因此已被完全淘汰",
      "C. 统计时分复用不需要在帧中携带地址信息",
      "D. 时分复用不需要时钟同步"], "A",
     "三种复用分别按频带、固定时隙、按需时隙划分共享资源；STDM 因按需分配而需带地址信息，利用率最高。",
     "medium", ["频分复用、时分复用与统计时分复用", "频分复用", "时分复用", "统计时分复用"]),

    ("数字传输系统采用时分复用把多路 64 kbit/s 话路复用到高速干线上，其与时分复用帧结构直接相关的参数是：", "choice",
     ["A. 帧周期内的时隙数与每时隙比特数", "B. 光纤的折射率", "C. 天线的增益", "D. 路由跳数"], "A",
     "E1/T1 的速率由帧结构决定：帧周期 125 μs、每帧时隙数与每时隙 8 bit 共同决定最终速率。",
     "hard", ["数字传输系统", "TDM帧", "E1时分复用帧"]),
]

# ============================================================
# 二、学生画像：能力系数 + 个性化薄弱板块
# ============================================================
# 薄弱板块（节点名集合）
WEAK_GROUPS = {
    "复用技术": ["频分复用", "时分复用", "统计时分复用", "同步时分复用", "异步时分复用", "波分复用",
                 "密集波分复用", "码分复用", "复用", "信道复用技术", "TDM帧", "STDM帧",
                 "频分复用、时分复用与统计时分复用"],
    "宽带接入": ["ADSL", "ADSL2", "ADSL2+", "HDSL", "SDSL", "VDSL", "xDSL技术", "DMT调制技术",
                 "DSLAM", "用户接口盒", "电话分离器", "用户线", "HFC网", "CATV网", "HFC宽带接入工程",
                 "FTTx技术", "宽带接入技术", "宽频谱与双向传输", "线路质量评测与故障定位"],
    "调制编码": ["调制", "基带调制", "带通调制", "调幅", "调频", "调相", "正交振幅调制", "自适应调制",
                 "PCM体制", "PCM采样编码", "码元", "基带信号", "通信方式与信号调制"],
    "传输媒体": ["双绞线", "无屏蔽双绞线", "屏蔽双绞线", "同轴电缆", "光缆", "光纤", "光纤的特点",
                 "光纤主干", "传输媒体", "导向传输媒体", "非导向传输媒体", "微波接力通信的缺点", "集中器"],
    "数字传输": ["数字传输系统", "E1标准", "T1标准", "E1时分复用帧", "T1时分复用帧", "SDH", "SONET",
                 "SONET与SDH", "数字信号", "模拟信号"],
    "基本概念": ["物理层", "物理层基本概念", "物理层规程", "机械特性", "电气特性", "功能特性", "过程特性",
                 "数据通信系统模型", "源系统", "目的系统", "传输系统", "发送器", "消息", "数据", "信号",
                 "信道", "信道基本概念", "信道极限容量", "信噪比", "信道能够通过的频率范围",
                 "单向通信", "双向交替通信", "双向同时通信", "结点体系结构", "数据通信基础"],
}

STUDENT_PROFILES = [
    # (username, 能力系数, 正确率区间, 薄弱环节, 人设)
    ("stu01", 0.90, (0.88, 0.95), ["数字传输"], "学优生，整体扎实，仅数字传输体制偶有失误"),
    ("stu02", 0.82, (0.80, 0.88), ["调制编码"], "上游生，概念清晰，带通调制类题目易混淆"),
    ("stu03", 0.72, (0.70, 0.80), ["复用技术"], "中上生，复用技术（STDM/CDM）掌握不牢"),
    ("stu04", 0.64, (0.62, 0.73), ["宽带接入"], "中等生，计算题尚可，xDSL/接入网部分薄弱"),
    ("stu05", 0.55, (0.53, 0.65), ["传输媒体", "数字传输"], "中等偏下，传输媒体与数字传输双弱"),
    ("stu06", 0.45, (0.43, 0.56), ["基本概念", "复用技术"], "薄弱生，物理层四特性与复用概念模糊"),
    ("stu07", 0.36, (0.34, 0.47), ["调制编码", "宽带接入"], "学困生，调制与接入网错误集中"),
    ("stu08", 0.28, (0.26, 0.40), ["复用技术", "数字传输", "传输媒体"], "学困生，多个板块存在系统性缺口"),
    # 以下两个是课程 1 已选课的真实账号，一并补齐，使全班 10 人都有学情数据
    ("hhhh", 0.78, (0.75, 0.85), ["传输媒体"], "良好水平，传输媒体类题目偶有失误"),
    ("hhh", 0.68, (0.66, 0.76), ["复用技术"], "中上水平，复用技术（STDM/波分复用）掌握不牢"),
]


def load_nodes():
    """从 Neo4j 读取课程 1 的全部知识点节点（新图谱）。"""
    driver = GraphDatabase.driver(NEO4J_URI, auth=NEO4J_AUTH)
    try:
        with driver.session() as s:
            rows = [
                {
                    "node_id": r["node_id"], "name": r["name"], "type": r["type"],
                    "exam_scope": bool(r.get("exam_scope", True)),
                }
                for r in s.run(
                    "MATCH (n:KnowledgeNode {course_id: $cid}) "
                    "RETURN n.node_id AS node_id, n.name AS name, n.type AS type, "
                    "       COALESCE(n.exam_scope, true) AS exam_scope "
                    "ORDER BY n.name",
                    cid=COURSE_ID,
                )
            ]
    finally:
        driver.close()
    return rows


def cleanup(cur, valid_node_ids, student_ids):
    """清理：本脚本上一轮产生的数据 + 指向已删除知识点的历史演示数据。"""
    stats = {}

    # 0. 幂等：先回滚本脚本上一轮写入的内容
    new_stems = [q[0] for q in NEW_QUESTIONS]
    cur.execute(
        "SELECT id FROM questions WHERE course_id=%s AND stem IN (%s)"
        % ("%s", ",".join(["%s"] * len(new_stems))),
        (COURSE_ID, *new_stems))
    old_ids = [r["id"] for r in cur.fetchall()]
    if old_ids:
        f = ",".join(["%s"] * len(old_ids))
        for tbl in ("submissions", "wrong_book", "question_kp_tags", "exam_questions"):
            cur.execute(f"DELETE FROM {tbl} WHERE question_id IN ({f})", old_ids)
        cur.execute(f"DELETE FROM questions WHERE id IN ({f})", old_ids)
    stats["reset_prev_questions"] = len(old_ids)

    cur.execute("SELECT id FROM exams WHERE course_id=%s AND title LIKE '【物理层】%%'", (COURSE_ID,))
    prev_eids = [r["id"] for r in cur.fetchall()]
    if prev_eids:
        f = ",".join(["%s"] * len(prev_eids))
        cur.execute(f"DELETE FROM submissions WHERE exam_id IN ({f})", prev_eids)
        cur.execute(f"DELETE FROM exam_questions WHERE exam_id IN ({f})", prev_eids)
        cur.execute(f"DELETE FROM exams WHERE id IN ({f})", prev_eids)
    stats["reset_prev_exams"] = len(prev_eids)

    if student_ids:
        f = ",".join(["%s"] * len(student_ids))
        # 只清理课程 1 范围内的数据，避免影响学生在其他课程的记录
        cur.execute(
            f"DELETE FROM submissions WHERE user_id IN ({f}) AND ("
            f"  exam_id IN (SELECT id FROM exams WHERE course_id=%s)"
            f"  OR question_id IN (SELECT id FROM questions WHERE course_id=%s))",
            (*student_ids, COURSE_ID, COURSE_ID))
        cur.execute(f"DELETE FROM wrong_book WHERE user_id IN ({f}) AND course_id=%s",
                    (*student_ids, COURSE_ID))
        cur.execute(f"DELETE FROM study_progress WHERE user_id IN ({f}) AND course_id=%s",
                    (*student_ids, COURSE_ID))
    stats["reset_student_rows"] = True

    # 1. 演示题（题干含“演示”二字的造数题目）
    cur.execute(
        "SELECT id FROM questions WHERE course_id=%s AND stem LIKE '%%演示%%'", (COURSE_ID,))
    demo_qids = [r["id"] for r in cur.fetchall()]
    if demo_qids:
        fmt = ",".join(["%s"] * len(demo_qids))
        for tbl in ("submissions", "wrong_book", "question_kp_tags", "exam_questions"):
            cur.execute(f"DELETE FROM {tbl} WHERE question_id IN ({fmt})", demo_qids)
        cur.execute(f"DELETE FROM questions WHERE id IN ({fmt})", demo_qids)
    stats["deleted_demo_questions"] = len(demo_qids)

    # 2. 【班级演示】考试
    cur.execute("SELECT id FROM exams WHERE course_id=%s AND title LIKE '【班级演示】%%'", (COURSE_ID,))
    demo_eids = [r["id"] for r in cur.fetchall()]
    if demo_eids:
        fmt = ",".join(["%s"] * len(demo_eids))
        cur.execute(f"DELETE FROM submissions WHERE exam_id IN ({fmt})", demo_eids)
        cur.execute(f"DELETE FROM exam_questions WHERE exam_id IN ({fmt})", demo_eids)
        cur.execute(f"DELETE FROM exams WHERE id IN ({fmt})", demo_eids)
    stats["deleted_demo_exams"] = len(demo_eids)

    # 3. 目标学生指向旧知识点的 study_progress
    if student_ids:
        fmt_u = ",".join(["%s"] * len(student_ids))
        fmt_n = ",".join(["%s"] * len(valid_node_ids)) if valid_node_ids else "''"
        cur.execute(
            f"DELETE FROM study_progress WHERE course_id=%s AND user_id IN ({fmt_u}) "
            f"AND node_id NOT IN ({fmt_n})",
            (COURSE_ID, *student_ids, *valid_node_ids),
        )
    stats["deleted_stale_progress"] = cur.rowcount
    return stats


def retag_existing_questions(cur, name2id):
    """把有效旧题的知识点标签从“节点名”改写为新的 node_id。"""
    cur.execute(
        "SELECT qkt.id AS tag_id, qkt.node_id AS old_node FROM question_kp_tags qkt "
        "JOIN questions q ON q.id = qkt.question_id WHERE q.course_id = %s", (COURSE_ID,))
    tags = cur.fetchall()
    updated, removed = 0, 0
    for t in tags:
        old = t["old_node"]
        if old in name2id:
            new_id = name2id[old]
            if new_id != old:
                cur.execute("UPDATE question_kp_tags SET node_id=%s WHERE id=%s", (new_id, t["tag_id"]))
                updated += 1
    # 去掉重复标签
    cur.execute(
        "SELECT question_id, node_id, MIN(id) AS keep_id FROM question_kp_tags "
        "GROUP BY question_id, node_id HAVING COUNT(*) > 1")
    for r in cur.fetchall():
        cur.execute("DELETE FROM question_kp_tags WHERE question_id=%s AND node_id=%s AND id<>%s",
                    (r["question_id"], r["node_id"], r["keep_id"]))
        removed += cur.rowcount
    return {"retagged": updated, "dup_removed": removed}


def insert_questions(cur, name2id):
    """插入新题目并打标签。返回 {question_id: (difficulty, [node_id...])}。"""
    meta = {}
    missing = set()
    for stem, qtype, options, answer, analysis, difficulty, kp_names in NEW_QUESTIONS:
        cur.execute(
            "INSERT INTO questions (course_id, type, stem, options, answer, analysis, difficulty, "
            "source, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,'manual',%s)",
            (COURSE_ID, qtype, stem,
             json.dumps(options, ensure_ascii=False) if options else None,
             answer, analysis, difficulty, TEACHER_ID),
        )
        qid = cur.lastrowid
        node_ids = []
        for nm in kp_names:
            nid = name2id.get(nm)
            if not nid:
                missing.add(nm)
                continue
            if nid in node_ids:
                continue
            cur.execute("INSERT INTO question_kp_tags (question_id, node_id) VALUES (%s,%s)", (qid, nid))
            node_ids.append(nid)
        meta[qid] = (difficulty, node_ids)
    if missing:
        print("  ! 未匹配到新节点的知识点名：", sorted(missing))
    return meta


def build_exams(cur, pool_qids, meta):
    """组两套卷：随堂练习（practice，20题×5分）+ 章节测验（exam，25题×4分）。"""
    def pick(diffs, n):
        cand = [q for q in pool_qids if meta[q][0] in diffs]
        random.shuffle(cand)
        return cand[:n]

    practice_q = pick(["easy"], 10) + pick(["medium"], 10)
    exam_q = pick(["easy"], 8) + pick(["medium"], 11) + pick(["hard"], 6)
    exams = []
    for title, etype, qids, per_score in [
        ("【物理层】随堂练习", "practice", practice_q, 5),
        ("【物理层】章节测验", "exam", exam_q, 4),
    ]:
        cur.execute(
            "INSERT INTO exams (course_id, title, total_score, time_limit, status, "
            "exam_type, deadline, allow_redo, created_by) "
            "VALUES (%s,%s,100,%s,'published',%s,NULL,%s,%s)",
            (COURSE_ID, title,
             45 if etype == "practice" else 60, etype,
             1 if etype == "practice" else 0, TEACHER_ID),
        )
        eid = cur.lastrowid
        for i, qid in enumerate(qids):
            cur.execute(
                "INSERT INTO exam_questions (exam_id, question_id, score, order_num) VALUES (%s,%s,%s,%s)",
                (eid, qid, per_score, i + 1))
        exams.append((eid, title, qids, per_score))
    return exams


def answer_payload(cur, qid, correct):
    cur.execute("SELECT type, options, answer FROM questions WHERE id=%s", (qid,))
    q = cur.fetchone()
    qtype, answer = q["type"], q["answer"]
    if correct:
        return answer
    if qtype == "true_false":
        return "F" if answer in ("T", "1", "true", "True") else "T"
    if qtype == "choice":
        opts = ["A", "B", "C", "D"]
        wrong = [o for o in opts if o != answer]
        return random.choice(wrong)
    return "（作答有误）"


def main():
    nodes = load_nodes()
    if not nodes:
        print("Neo4j 中没有课程 1 的知识点节点，终止。")
        return
    name2id = {n["name"]: n["node_id"] for n in nodes}
    node_ids = [n["node_id"] for n in nodes]
    print(f"读取到新知识点 {len(nodes)} 个（章节：物理层）")

    conn = pymysql.connect(**MYSQL_CFG)
    cur = conn.cursor()

    # 学生 id
    wanted = [p[0] for p in STUDENT_PROFILES]
    cur.execute(
        "SELECT id, username FROM users WHERE username IN (%s) ORDER BY username"
        % ",".join(["%s"] * len(wanted)), wanted)
    users = {r["username"]: r["id"] for r in cur.fetchall()}
    targets = [(users[u], u, ab, cr, weak, desc) for u, ab, cr, weak, desc in STUDENT_PROFILES if u in users]
    print(f"目标学生 {len(targets)} 人：{[t[1] for t in targets]}")

    # ── 清理 ──
    stats = cleanup(cur, node_ids, [t[0] for t in targets])
    print("清理：", stats)

    # ── 重新打标签 ──
    rt = retag_existing_questions(cur, name2id)
    print("旧题重打标签：", rt)

    # ── 新题 ──
    new_meta = insert_questions(cur, name2id)
    print(f"新增题目 {len(new_meta)} 道")

    # 题库池：课程 1 中知识点标签落在新节点上的所有题目
    fmt_n = ",".join(["%s"] * len(node_ids))
    cur.execute(
        f"SELECT DISTINCT q.id AS qid, q.type AS qtype, q.difficulty AS difficulty, q.answer AS answer "
        f"FROM questions q JOIN question_kp_tags t ON t.question_id = q.id "
        f"WHERE q.course_id = %s AND t.node_id IN ({fmt_n}) ORDER BY q.id",
        (COURSE_ID, *node_ids))
    pool = cur.fetchall()
    meta = {r["qid"]: (r["difficulty"], []) for r in pool}
    cur.execute(
        f"SELECT t.question_id AS qid, t.node_id AS nid FROM question_kp_tags t "
        f"JOIN questions q ON q.id = t.question_id WHERE q.course_id = %s AND t.node_id IN ({fmt_n})",
        (COURSE_ID, *node_ids))
    for r in cur.fetchall():
        meta.setdefault(r["qid"], ("medium", []))[1].append(r["nid"])
    print(f"可用题库池 {len(meta)} 道（均已关联新知识点）")

    # ── 组卷 ──
    exams = build_exams(cur, list(meta.keys()), meta)
    print("组卷：", [(e[1], len(e[2])) for e in exams])

    # ── 生成作答 / 错题本 / 知识点标记 ──
    diff_factor = {"easy": 1.12, "medium": 1.0, "hard": 0.82}
    summary = []
    total_sub = 0

    for uid, uname, ability, (c_lo, c_hi), weak_names, desc in targets:
        weak_set = set()
        for g in weak_names:
            weak_set |= set(WEAK_GROUPS.get(g, []))

        node_stat = {}  # node_id -> [correct, total]
        base_rate = random.uniform(c_lo, c_hi)

        # 1) 两套卷作答
        for eid, title, qids, per_score in exams:
            submit_day = 12 if "练习" in title else 5
            for qid in qids:
                nids = meta[qid][1]
                is_weak = bool(weak_set & set(nids))
                p = base_rate * diff_factor.get(meta[qid][0], 1.0)
                if is_weak:
                    p *= 0.45
                p = min(0.97, max(0.04, p))
                ok = random.random() < p
                at = TODAY - timedelta(days=submit_day) + timedelta(
                    hours=random.randint(9, 21), minutes=random.randint(0, 59))
                cur.execute(
                    "INSERT INTO submissions (user_id, exam_id, question_id, student_answer, is_correct, "
                    "score, submitted_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (uid, eid, qid, answer_payload(cur, qid, ok), ok,
                     float(per_score) if ok else 0.0, at))
                total_sub += 1
                for nid in nids:
                    st = node_stat.setdefault(nid, [0, 0])
                    st[1] += 1
                    st[0] += 1 if ok else 0
                if not ok:
                    cur.execute(
                        "INSERT INTO wrong_book (user_id, course_id, question_id, wrong_count, "
                        "last_wrong_at, is_redo_correct) VALUES (%s,%s,%s,%s,%s,%s) "
                        "ON DUPLICATE KEY UPDATE wrong_count=wrong_count+1, last_wrong_at=VALUES(last_wrong_at)",
                        (uid, COURSE_ID, qid, 1, at, 0))

        # 2) 单题练习（近 20 天零散做题，制造学习趋势；覆盖度随能力提高，保证每个知识点都有作答证据）
        attempt_prob = 0.55 + 0.45 * ability
        practice_pool = [q for q in meta if random.random() < attempt_prob]
        for qid in practice_pool:
            nids = meta[qid][1]
            is_weak = bool(weak_set & set(nids))
            p = base_rate * diff_factor.get(meta[qid][0], 1.0)
            if is_weak:
                p *= 0.45
            p = min(0.97, max(0.04, p))
            ok = random.random() < p
            at = TODAY - timedelta(days=random.randint(1, 20),
                                   hours=random.randint(8, 22))
            cur.execute(
                "INSERT INTO submissions (user_id, exam_id, question_id, student_answer, is_correct, "
                "score, submitted_at) VALUES (%s,NULL,%s,%s,%s,%s,%s)",
                (uid, qid, answer_payload(cur, qid, ok), ok,
                 10.0 if ok else 0.0, at))
            total_sub += 1
            for nid in nids:
                st = node_stat.setdefault(nid, [0, 0])
                st[1] += 1
                st[0] += 1 if ok else 0
            if not ok:
                cur.execute(
                    "INSERT INTO wrong_book (user_id, course_id, question_id, wrong_count, "
                    "last_wrong_at, is_redo_correct) VALUES (%s,%s,%s,%s,%s,%s) "
                    "ON DUPLICATE KEY UPDATE wrong_count=wrong_count+1, last_wrong_at=VALUES(last_wrong_at)",
                    (uid, COURSE_ID, qid, 1, at, 0))

        # 2.5) 复习巩固（二刷：经过订正与复习后正确率提升，能力越高越常复盘）
        review_prob = 0.35 + 0.45 * ability
        for qid in meta:
            if random.random() > review_prob:
                continue
            nids = meta[qid][1]
            is_weak = bool(weak_set & set(nids))
            p = base_rate * diff_factor.get(meta[qid][0], 1.0)
            if is_weak:
                p *= 0.45
            p = min(0.97, max(0.04, p))
            p2 = min(0.97, p + (1 - p) * 0.55)      # 复习后提升
            ok = random.random() < p2
            at = TODAY - timedelta(days=random.randint(0, 6), hours=random.randint(8, 22))
            cur.execute(
                "INSERT INTO submissions (user_id, exam_id, question_id, student_answer, is_correct, "
                "score, submitted_at) VALUES (%s,NULL,%s,%s,%s,%s,%s)",
                (uid, qid, answer_payload(cur, qid, ok), ok, 10.0 if ok else 0.0, at))
            total_sub += 1
            for nid in nids:
                st = node_stat.setdefault(nid, [0, 0])
                st[1] += 1
                st[0] += 1 if ok else 0

        # 3) 错题订正：能力越高，订正率越高
        cur.execute("SELECT id, question_id, last_wrong_at FROM wrong_book WHERE user_id=%s AND course_id=%s",
                    (uid, COURSE_ID))
        redo_rate = 0.25 + 0.6 * ability
        for w in cur.fetchall():
            if random.random() < redo_rate:
                cur.execute("UPDATE wrong_book SET is_redo_correct=1 WHERE id=%s", (w["id"],))
                # 订正记录：晚 1~4 天的单题练习，作答正确
                at = (w["last_wrong_at"] or TODAY) + timedelta(days=random.randint(1, 4))
                cur.execute(
                    "INSERT INTO submissions (user_id, exam_id, question_id, student_answer, is_correct, "
                    "score, submitted_at) VALUES (%s,NULL,%s,%s,1,10.0,%s)",
                    (uid, w["question_id"], answer_payload(cur, w["question_id"], True), at))
                total_sub += 1
                for nid in meta.get(w["question_id"], ("medium", []))[1]:
                    st = node_stat.setdefault(nid, [0, 0])
                    st[1] += 1
                    st[0] += 1

        # 4) 知识点标记：能力 + 客观正确率 + 薄弱板块惩罚
        scored = []
        for n in nodes:
            nid = n["node_id"]
            corr, tot = node_stat.get(nid, (0, 0))
            evidence = corr / tot if tot else 0.5
            s = 0.55 * ability + 0.45 * evidence + random.uniform(-0.10, 0.10)
            if n["name"] in weak_set:
                s -= 0.22
            scored.append((s, nid))

        n_total = len(nodes)
        m_ratio = min(0.92, max(0.15, ability * 1.05))
        l_ratio = 0.10 + 0.10 * (1 - ability)
        u_ratio = 0.06 + 0.16 * (1 - ability)
        n_m = int(n_total * m_ratio)
        n_l = int(n_total * l_ratio)
        n_u = int(n_total * u_ratio)
        while n_m + n_l + n_u > n_total:
            if n_m > 0:
                n_m -= 1
            elif n_l > 0:
                n_l -= 1
            else:
                n_u -= 1
        scored.sort(key=lambda x: -x[0])
        mark_plan = {}
        for idx, (_s, nid) in enumerate(scored):
            if idx < n_m:
                mark_plan[nid] = "mastered"
            elif idx < n_m + n_l:
                mark_plan[nid] = "learning"
            elif idx < n_m + n_l + n_u:
                mark_plan[nid] = "unfamiliar"
            else:
                mark_plan[nid] = None  # 从未接触

        for nid, status in mark_plan.items():
            if not status:
                continue
            at = TODAY - timedelta(days=random.randint(0, 26), hours=random.randint(8, 22))
            cur.execute(
                "INSERT INTO study_progress (user_id, course_id, node_id, status, exam_scope, updated_at) "
                "VALUES (%s,%s,%s,%s,1,%s) ON DUPLICATE KEY UPDATE status=VALUES(status), "
                "exam_scope=VALUES(exam_scope), updated_at=VALUES(updated_at)",
                (uid, COURSE_ID, nid, status, at))

        m_cnt = sum(1 for v in mark_plan.values() if v == "mastered")
        l_cnt = sum(1 for v in mark_plan.values() if v == "learning")
        u_cnt = sum(1 for v in mark_plan.values() if v == "unfamiliar")
        tot_q = sum(v[1] for v in node_stat.values())
        corr_q = sum(v[0] for v in node_stat.values())
        summary.append({
            "username": uname, "ability": ability, "desc": desc,
            "mastered": m_cnt, "learning": l_cnt, "unfamiliar": u_cnt,
            "untouched": n_total - m_cnt - l_cnt - u_cnt,
            "questions": tot_q,
            "correct_rate": round(corr_q / max(tot_q, 1) * 100, 1),
            "weak": "/".join(weak_names),
        })

    conn.commit()

    # ── 汇总输出 ──
    print("\n=== 学情造数完成 ===")
    print(f"{'学生':<8}{'能力':<7}{'已掌握':<7}{'学习中':<7}{'不熟悉':<7}{'未接触':<7}{'做题':<7}{'正确率':<8}薄弱板块")
    for s in summary:
        print(f"{s['username']:<8}{s['ability']:<7}{s['mastered']:<7}{s['learning']:<7}"
              f"{s['unfamiliar']:<7}{s['untouched']:<7}{s['questions']:<7}{str(s['correct_rate'])+'%':<8}{s['weak']}")
    print(f"\n知识点总数 {len(nodes)}｜新增题目 {len(new_meta)}｜题库池 {len(meta)}｜作答记录 {total_sub}")
    cur.execute("SELECT COUNT(*) n FROM study_progress WHERE course_id=%s", (COURSE_ID,))
    print("study_progress 总数：", cur.fetchone()["n"])
    cur.execute("SELECT COUNT(*) n FROM submissions WHERE exam_id IN (SELECT id FROM exams WHERE course_id=%s)",
                (COURSE_ID,))
    print("考试作答总数：", cur.fetchone()["n"])
    cur.execute("SELECT COUNT(*) n FROM wrong_book WHERE course_id=%s", (COURSE_ID,))
    print("错题本总数：", cur.fetchone()["n"])
    conn.close()


if __name__ == "__main__":
    main()
