import json
import unittest
from unittest.mock import patch

from dify_client import extract_knowledge
from workflow_v4 import run_configured_extraction_workflow
from services.relation_examples import load_examples, retrieve_examples
from services.relation_validation import (
    ground_nodes,
    govern_competition_relations,
    apply_curated_relation_rules,
    disambiguate_model_layers,
    ensure_curated_structure_nodes,
    ensure_catalog_entities,
    hierarchy_depth,
    infer_explicit_semantic_relations,
    remove_course_container_nodes,
    validate_relation_evidence,
    weak_component_count,
)


class RelationExampleLibraryTest(unittest.TestCase):
    def test_cleaned_library_has_exact_blocks_and_crc_negative(self):
        examples = load_examples()
        self.assertEqual(len(examples), 20)
        hits = retrieve_examples("数据链路层使用 CRC 完成差错检测", top_k=5)
        self.assertTrue(any("CRC差错检测 → 数据链路层" in item for item in hits))


class EvidenceValidationTest(unittest.TestCase):
    document = (
        "数据链路层使用CRC完成差错检测。\n"
        "IPSec、SSL/TLS、PGP和SAVI都是网络安全相关机制。\n"
        "在学习HTTP协议之前，应先掌握TCP连接的工作原理。"
    )

    def test_explicit_application_relations_are_recovered_from_source(self):
        document = "ADSL采用离散多音调DMT调制技术。DMT调制技术采用频分复用的方法划分子信道。"
        nodes, _ = ground_nodes([
            {"id": "adsl", "name": "ADSL"},
            {"id": "dmt", "name": "DMT调制技术"},
            {"id": "fdm", "name": "频分复用"},
        ], document)
        relations, warnings = infer_explicit_semantic_relations(nodes, [], document)
        triples = {(r["source"], r["target"], r["relType"]) for r in relations}
        self.assertIn(("adsl", "dmt", "APPLICATION"), triples)
        self.assertIn(("dmt", "fdm", "APPLICATION"), triples)
        self.assertTrue(warnings)

    def test_generic_explicit_application_is_not_limited_to_curated_names(self):
        document = "数据链路层使用CRC差错检测完成帧传输中的差错识别。"
        nodes, _ = ground_nodes([
            {"id": "link", "name": "数据链路层"},
            {"id": "crc", "name": "CRC差错检测"},
        ], document)
        relations, _ = infer_explicit_semantic_relations(nodes, [], document)
        self.assertIn(
            ("link", "crc", "APPLICATION"),
            {(r["source"], r["target"], r["relType"]) for r in relations},
        )

    def test_generic_explicit_prerequisite_is_recovered_from_learning_order(self):
        document = "在学习HTTP协议之前，应先掌握TCP连接。"
        nodes, _ = ground_nodes([
            {"id": "tcp", "name": "TCP连接"},
            {"id": "http", "name": "HTTP协议"},
        ], document)
        relations, _ = infer_explicit_semantic_relations(nodes, [], document)
        self.assertIn(
            ("tcp", "http", "PREREQUISITE"),
            {(r["source"], r["target"], r["relType"]) for r in relations},
        )

    def test_explicit_dependency_is_auditable_prerequisite(self):
        document = "可靠数据传输依赖于差错检测。"
        nodes, _ = ground_nodes([
            {"id": "detect", "name": "差错检测"},
            {"id": "reliable", "name": "可靠数据传输"},
        ], document)
        relations, _ = infer_explicit_semantic_relations(nodes, [], document)
        self.assertIn(
            ("detect", "reliable", "PREREQUISITE"),
            {(r["source"], r["target"], r["relType"]) for r in relations},
        )

    def test_explicit_related_relation_is_recovered(self):
        document = "拥塞控制与流量控制密切相关。"
        nodes, _ = ground_nodes([
            {"id": "congestion", "name": "拥塞控制"},
            {"id": "flow", "name": "流量控制"},
        ], document)
        relations, _ = infer_explicit_semantic_relations(nodes, [], document)
        self.assertEqual(len(relations), 1)
        self.assertEqual(relations[0]["relType"], "RELATED_TO")

    def test_competition_governance_deduplicates_and_resolves_pair_conflict(self):
        nodes = [
            {"id": "adsl", "name": "ADSL", "source_verified": True},
            {"id": "dmt", "name": "DMT调制技术", "source_verified": True},
        ]
        evidence = "ADSL采用DMT调制技术。"
        relations, stats, _ = govern_competition_relations(nodes, [
            {"source": "adsl", "target": "dmt", "relType": "CONTAINS",
             "review_status": "structural_inference"},
            {"source": "adsl", "target": "dmt", "relType": "APPLICATION",
             "evidence": evidence, "evidence_verified": True, "confidence": .95},
            {"source": "adsl", "target": "dmt", "relType": "APPLICATION",
             "evidence": evidence, "evidence_verified": True, "confidence": .80},
        ])
        self.assertEqual([(r["source"], r["target"], r["relType"]) for r in relations], [
            ("adsl", "dmt", "APPLICATION"),
        ])
        self.assertEqual(stats["exact_duplicates_removed"], 1)
        self.assertEqual(stats["conflicts_removed"], 1)

    def test_legacy_extension_with_dependency_evidence_becomes_forward_prerequisite(self):
        nodes = [{"id": "tdm", "name": "时分复用"}, {"id": "stdm", "name": "统计时分复用"}]
        relations, stats, _ = govern_competition_relations(nodes, [{
            "source": "stdm", "target": "tdm", "relType": "EXTENDS_FROM",
            "evidence": "统计时分复用是一种改进的时分复用。",
            "evidence_verified": True,
        }])
        self.assertEqual(
            [(r["source"], r["target"], r["relType"]) for r in relations],
            [("tdm", "stdm", "PREREQUISITE")],
        )
        self.assertEqual(stats["canonicalized"], 1)
    def test_competition_governance_maps_legacy_semantics_and_collapses_reverse_related(self):
        nodes = [{"id": "a", "name": "A协议"}, {"id": "b", "name": "B协议"}]
        relations, stats, _ = govern_competition_relations(nodes, [
            {"source": "a", "target": "b", "relType": "CONTRASTS_WITH", "confidence": .9},
            {"source": "b", "target": "a", "relType": "RELATED_TO", "confidence": .8},
        ])
        self.assertEqual(len(relations), 1)
        self.assertEqual(relations[0]["relType"], "RELATED_TO")
        self.assertEqual(stats["canonicalized"], 1)
        self.assertEqual(stats["exact_duplicates_removed"], 1)

    def test_generic_explicit_patterns_do_not_add_edges_for_cooccurrence_only(self):
        document = "数据链路层与CRC差错检测都是本章需要掌握的知识点。"
        nodes, _ = ground_nodes([
            {"id": "link", "name": "数据链路层"},
            {"id": "crc", "name": "CRC差错检测"},
        ], document)
        relations, _ = infer_explicit_semantic_relations(nodes, [], document)
        self.assertEqual(relations, [])

    def test_explicit_extension_relation_is_recovered_from_source(self):
        document = "HFC网是在有线电视网CATV的基础上开发的一种居民宽带接入网。"
        nodes, _ = ground_nodes([
            {"id": "hfc", "name": "HFC网"},
            {"id": "catv", "name": "CATV"},
        ], document)
        relations, _ = infer_explicit_semantic_relations(nodes, [], document)
        self.assertIn(
            ("catv", "hfc", "PREREQUISITE"),
            {(r["source"], r["target"], r["relType"]) for r in relations},
        )

    def test_explicit_statistical_tdm_extension_is_recovered(self):
        document = "统计时分复用STDM是一种改进的时分复用，它能明显提高信道利用率。"
        nodes, _ = ground_nodes([
            {"id": "stdm", "name": "统计时分复用"},
            {"id": "tdm", "name": "时分复用"},
        ], document)
        relations, _ = infer_explicit_semantic_relations(nodes, [], document)
        self.assertIn(
            ("tdm", "stdm", "PREREQUISITE"),
            {(r["source"], r["target"], r["relType"]) for r in relations},
        )

    def test_explicit_adsl_adaptive_modulation_application_is_recovered(self):
        document = "ADSL采用自适应调制技术使用户线能够传送尽可能高的数据率。"
        nodes, _ = ground_nodes([
            {"id": "adsl", "name": "ADSL"},
            {"id": "adaptive", "name": "自适应调制"},
        ], document)
        relations, _ = infer_explicit_semantic_relations(nodes, [], document)
        self.assertIn(
            ("adsl", "adaptive", "APPLICATION"),
            {(r["source"], r["target"], r["relType"]) for r in relations},
        )

    def test_reverse_wording_extension_relation_is_recovered(self):
        document = "ITU-T以美国标准SONET为基础，制定出国际标准同步数字系列SDH。"
        nodes, _ = ground_nodes([
            {"id": "sonet", "name": "SONET"},
            {"id": "sdh", "name": "SDH"},
        ], document)
        relations, _ = infer_explicit_semantic_relations(nodes, [], document)
        self.assertIn(
            ("sonet", "sdh", "PREREQUISITE"),
            {(r["source"], r["target"], r["relType"]) for r in relations},
        )

    def test_explicit_comparison_relation_is_recovered_from_source(self):
        document = "SONET和SDH的主要不同点是：SDH的基本速率为155.52Mb/s。"
        nodes, _ = ground_nodes([
            {"id": "sonet", "name": "SONET"},
            {"id": "sdh", "name": "SDH"},
        ], document)
        relations, _ = infer_explicit_semantic_relations(nodes, [], document)
        self.assertEqual(relations[0]["relType"], "CONTRASTS_WITH")

    def test_question_prompt_does_not_create_a_factual_comparison(self):
        document = "2-17 试比较xDSL、HFC以及FTTx接入技术的优缺点。"
        nodes, _ = ground_nodes([
            {"id": "xdsl", "name": "xDSL"},
            {"id": "hfc", "name": "HFC"},
            {"id": "fttx", "name": "FTTx"},
        ], document)
        relations, _ = infer_explicit_semantic_relations(nodes, [], document)
        self.assertEqual(relations, [])

    def test_contrast_cue_does_not_connect_unrelated_entities_in_long_paragraph(self):
        document = "物理层考虑怎样在传输媒体上传输数据比特流，而不是指具体的传输媒体。"
        nodes, _ = ground_nodes([
            {"id": "physical", "name": "物理层"},
            {"id": "media", "name": "传输媒体"},
        ], document)
        relations, _ = infer_explicit_semantic_relations(nodes, [], document)
        self.assertEqual(relations, [])

    def test_catalog_recovers_relation_endpoints_only_from_exact_source(self):
        nodes, warnings = ensure_catalog_entities(
            [], "HFC网是在有线电视网CATV的基础上开发的。SONET和SDH存在不同点。",
        )
        names = {node["name"] for node in nodes}
        self.assertTrue({"HFC网", "CATV网", "SONET", "SDH"} <= names)
        self.assertNotIn("ADSL2", names)
        self.assertTrue(warnings)

    def test_unverified_node_summary_is_replaced_with_original_sentence(self):
        nodes, _ = ground_nodes([
            {"id": "crc", "name": "CRC差错检测", "source_text": "CRC是一种常见检错方法"}
        ], self.document)
        self.assertTrue(nodes[0]["source_verified"])
        self.assertEqual(nodes[0]["source_text"], "数据链路层使用CRC完成差错检测。")

    def test_bad_prerequisites_are_rejected_and_explicit_order_is_kept(self):
        nodes = [
            {"id": "savi", "name": "SAVI"}, {"id": "ipsec", "name": "IPSec协议"},
            {"id": "tcp", "name": "TCP连接"}, {"id": "http", "name": "HTTP协议"},
        ]
        nodes, _ = ground_nodes(nodes, self.document)
        accepted, rejected, _ = validate_relation_evidence(nodes, [
            {"source": "savi", "target": "ipsec", "relType": "PREREQUISITE"},
            {"source": "tcp", "target": "http", "relType": "PREREQUISITE"},
            {"source": "http", "target": "tcp", "relType": "PREREQUISITE"},
        ], self.document)
        self.assertEqual([(rel["source"], rel["target"]) for rel in accepted], [("tcp", "http")])
        self.assertEqual(rejected[0]["rejection_reason"], "前置知识缺少明确的学习顺序原文证据")
        self.assertEqual(rejected[1]["rejection_reason"], "原文教学顺序不支持当前前置关系方向")

    def test_course_name_container_is_removed_without_flattening_clusters(self):
        nodes = [
            {"id": "root", "name": "计算机网络", "type": "课程"},
            {"id": "a", "name": "物理层", "hierarchy_anchor": True},
            {"id": "b", "name": "数据链路层", "hierarchy_anchor": True},
        ]
        relations = [
            {"source": "root", "target": "a", "relType": "SUB_CONCEPT"},
            {"source": "root", "target": "b", "relType": "SUB_CONCEPT"},
        ]
        nodes, relations, removed = remove_course_container_nodes(nodes, relations, "计算机网络")
        self.assertEqual(removed, 1)
        self.assertEqual({node["name"] for node in nodes}, {"物理层", "数据链路层"})
        self.assertEqual(relations, [])
        self.assertEqual(weak_component_count(nodes, relations), 2)

    def test_numbered_adjacent_paragraphs_do_not_alone_prove_model_hierarchy(self):
        document = "057\nOSI参考模型共7层。\n058\nOSI物理层定义如何传输比特。"
        nodes, _ = ground_nodes([
            {"id": "osi", "name": "OSI参考模型"},
            {"id": "physical", "name": "物理层"},
        ], document)
        accepted, rejected, _ = validate_relation_evidence(nodes, [
            {"source": "osi", "target": "physical", "relType": "SUB_CONCEPT"},
        ], document)
        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("原文不足", rejected[0]["rejection_reason"])

    def test_unstructured_adjacent_hierarchy_survives_with_trusted_topic_scope(self):
        document = "OSI参考模型共7层。\nOSI物理层定义如何传输比特。"
        nodes, _ = ground_nodes([
            {"id": "osi", "name": "OSI参考模型", "topic_scope": "OSI参考模型"},
            {"id": "physical", "name": "OSI物理层", "topic_scope": "OSI参考模型"},
        ], document)
        accepted, rejected, _ = validate_relation_evidence(nodes, [{
            "source": "osi", "target": "physical", "relType": "SUB_CONCEPT",
            "review_status": "structural_inference", "inference_basis": "stage2_topic_scope",
        }], document)
        self.assertEqual(len(accepted), 1)
        self.assertEqual(rejected, [])

    def test_feature_relation_uses_explicit_property_evidence(self):
        document = "SDN控制器具有集中控制和全局视野的特点。"
        nodes, _ = ground_nodes([
            {"id": "controller", "name": "SDN控制器"},
            {"id": "feature", "name": "集中控制"},
        ], document)
        accepted, rejected, _ = validate_relation_evidence(nodes, [{
            "source": "controller", "target": "feature", "relType": "HAS_FEATURE",
        }], document)
        self.assertEqual(len(accepted), 1)
        self.assertEqual(rejected, [])

    def test_grounding_replaces_definition_with_unsupported_acronym(self):
        document = "时分复用TDM按照时间划分共享信道。"
        nodes, warnings = ground_nodes([{
            "id": "tdm", "name": "时分复用", "source_text": document,
            "description": "FDM为每路分配独立频带。", "definition": "FDM资源专用。",
        }], document)
        self.assertEqual(nodes[0]["description"], document)
        self.assertEqual(nodes[0]["definition"], document)
        self.assertTrue(any("原文不支持缩写" in warning for warning in warnings))

    def test_application_direction_is_corrected_from_original_wording(self):
        document = "面向连接典型协议是TCP。"
        nodes, _ = ground_nodes([
            {"id": "tcp", "name": "TCP"},
            {"id": "service", "name": "面向连接服务"},
        ], document)
        accepted, _, _ = validate_relation_evidence(nodes, [
            {"source": "tcp", "target": "service", "relType": "APPLICATION"},
        ], document)
        self.assertEqual((accepted[0]["source"], accepted[0]["target"]), ("service", "tcp"))
        self.assertTrue(accepted[0]["direction_corrected"])

    def test_verified_relation_never_keeps_zero_confidence(self):
        document = "OSI与TCP/IP模型不同，OSI模型从未真正被实现。"
        nodes, _ = ground_nodes([
            {"id": "osi", "name": "OSI参考模型"},
            {"id": "tcpip", "name": "TCP/IP参考模型"},
        ], document)
        accepted, _, _ = validate_relation_evidence(nodes, [{
            "source": "osi", "target": "tcpip", "relType": "CONTRASTS_WITH",
            "evidence": document, "confidence": 0,
        }], document)
        self.assertGreater(accepted[0]["confidence"], 0)

    def test_curated_rules_create_two_level_network_hierarchy(self):
        document = "网络体系结构是层和协议的集合。OSI参考模型共7层。OSI物理层定义比特传输。"
        nodes, _ = ground_nodes([
            {"id": "architecture", "name": "网络体系结构"},
            {"id": "osi", "name": "OSI参考模型"},
            {"id": "physical", "name": "物理层"},
        ], document)
        nodes, _ = disambiguate_model_layers(nodes)
        relations, _ = apply_curated_relation_rules(nodes, [], document)
        self.assertEqual(hierarchy_depth(nodes, relations), 2)

    def test_curated_immediate_parent_replaces_position_fallback_parent(self):
        document = "双绞线可分为无屏蔽双绞线和屏蔽双绞线。"
        nodes, _ = ground_nodes([
            {"id": "media", "name": "导向传输媒体"},
            {"id": "twisted", "name": "双绞线"},
            {"id": "utp", "name": "无屏蔽双绞线"},
        ], document)
        fallback = [{
            "source": "media", "target": "utp", "relType": "SUB_CONCEPT",
            "evidence_verified": True,
            "inference_basis": "document_structure_position",
        }]
        relations, _ = apply_curated_relation_rules(nodes, fallback, document)
        triples = {(r["source"], r["target"], r["relType"]) for r in relations}
        self.assertNotIn(("media", "utp", "SUB_CONCEPT"), triples)
        self.assertIn(("twisted", "utp", "SUB_CONCEPT"), triples)

    def test_exchange_parent_is_recovered_from_exact_enumeration(self):
        document = "001\n计算机网络有三种核心交换方式：电路交换、报文交换和分组交换。"
        nodes, warnings = ensure_curated_structure_nodes([
            {"id": "circuit", "name": "电路交换"},
            {"id": "message", "name": "报文交换"},
            {"id": "packet", "name": "分组交换"},
        ], document)
        nodes, _ = ground_nodes(nodes, document)
        relations, _ = apply_curated_relation_rules(nodes, [], document)
        self.assertIn("交换方式", {node["name"] for node in nodes})
        self.assertTrue(any("补全结构知识点" in warning for warning in warnings))
        self.assertEqual(weak_component_count(nodes, relations), 1)

    def test_same_named_osi_layers_are_not_reused_as_tcp_ip_layers(self):
        nodes = [{
            "id": "transport", "name": "传输层",
            "source_text": "OSI传输层：将数据从源端口发送到目的端口。",
        }]
        nodes, warnings = disambiguate_model_layers(nodes)
        self.assertEqual(nodes[0]["name"], "OSI传输层")
        self.assertTrue(warnings)

    def test_all_model_layers_receive_stable_qualified_names(self):
        nodes = [
            {"id": "physical", "name": "物理层", "source_text": "OSI物理层定义比特传输。"},
            {"id": "internet", "name": "互联网层", "source_text": "TCP/IP互联网层定义IP协议。"},
        ]
        nodes, _ = disambiguate_model_layers(nodes)
        self.assertEqual([node["name"] for node in nodes], ["OSI物理层", "TCP/IP互联网层"])

    def test_missing_backbone_nodes_are_recovered_from_exact_source(self):
        document = (
            "协议分层结构的必要性源于计算机网络的复杂与异构。\n"
            "SDN控制器集中控制，具有全局视野。"
        )
        nodes, _ = ensure_curated_structure_nodes([], document)
        self.assertEqual(
            {node["name"] for node in nodes},
            {"协议分层结构", "SDN控制器"},
        )

    def test_cross_model_hierarchy_is_rejected_even_in_comparison_paragraph(self):
        document = (
            "OSI应用层提供网络服务。TCP/IP参考模型共4层。"
            "TCP/IP应用层对应OSI会话层、表示层和应用层。"
        )
        nodes, _ = ground_nodes([
            {"id": "tcpip", "name": "TCP/IP参考模型"},
            {"id": "osi_app", "name": "OSI应用层"},
        ], document)
        accepted, rejected, _ = validate_relation_evidence(nodes, [{
            "source": "tcpip", "target": "osi_app", "relType": "SUB_CONCEPT",
        }], document)
        self.assertEqual(accepted, [])
        self.assertIn("不同参考模型", rejected[0]["rejection_reason"])

    def test_verified_model_relation_is_not_relabelled_as_curated(self):
        document = "OSI参考模型共7层。OSI物理层定义比特传输。"
        nodes, _ = ground_nodes([
            {"id": "osi", "name": "OSI参考模型"},
            {"id": "physical", "name": "物理层"},
        ], document)
        existing = [{
            "source": "osi", "target": "physical", "relType": "SUB_CONCEPT",
            "evidence": "OSI参考模型共7层。OSI物理层定义比特传输。",
            "evidence_verified": True, "confidence": 0.9, "review_status": "verified",
        }]
        relations, _ = apply_curated_relation_rules(nodes, existing, document)
        self.assertEqual(relations[0]["review_status"], "verified")


class DifyFinalResultTest(unittest.TestCase):
    def test_final_result_error_is_not_misread_as_success(self):
        payload = {"status": "error", "nodes": [], "relations": [], "error": "抽取质量不足"}
        with patch("dify_client._call_dify_workflow", return_value={"final_result": json.dumps(payload)}):
            with self.assertRaisesRegex(RuntimeError, "抽取质量不足"):
                extract_knowledge("正文", "计算机网络")

    def test_final_result_success_is_parsed(self):
        payload = {
            "status": "success",
            "nodes": [{"id": "n1", "name": "网络协议"}],
            "relations": [],
        }
        with patch("dify_client._call_dify_workflow", return_value={"final_result": json.dumps(payload)}):
            self.assertEqual(extract_knowledge("正文", "计算机网络")["nodes"][0]["name"], "网络协议")

    def test_configured_dify_postprocessing_removes_course_container(self):
        extracted = {
            "status": "success",
            "nodes": [
                {"id": "root", "name": "计算机网络", "type": "课程"},
                {"id": "n1", "name": "网络协议", "type": "概念", "source_text": "网络协议规定通信规则。"},
            ],
            "relations": [
                {"source": "root", "target": "n1", "relType": "SUB_CONCEPT"},
            ],
        }
        with patch("config.KNOWLEDGE_EXTRACT_ENGINE", "dify"), \
             patch("dify_client.extract_knowledge", return_value=extracted), \
             patch("workflow_v4.get_all_nodes", return_value=[]):
            result = run_configured_extraction_workflow(
                "网络协议规定通信规则。", "计算机网络", 5,
            )
        self.assertEqual([node["name"] for node in result["nodes"]], ["网络协议"])
        self.assertEqual(result["relations"], [])
        self.assertEqual(result["workflow_stats"]["removed_course_container_nodes"], 1)

    def test_failed_low_quality_fallback_is_not_written_as_success(self):
        fallback = {
            "nodes": [{"id": "n1", "name": "残缺节点"}],
            "relations": [],
            "quality_report": {"pass": False, "score": 0},
            "workflow_stats": {},
        }
        with patch("config.KNOWLEDGE_EXTRACT_ENGINE", "dify"), \
             patch("config.DIFY_EXTRACT_FALLBACK", "deepseek"), \
             patch("dify_client.extract_knowledge", side_effect=TimeoutError("timeout")), \
             patch("workflow_v4.run_extraction_workflow", return_value=fallback):
            with self.assertRaisesRegex(RuntimeError, "已停止写库"):
                run_configured_extraction_workflow("正文", "计算机网络", 5)

    def test_dify_timeout_is_exposed_when_fallback_disabled(self):
        with patch("config.KNOWLEDGE_EXTRACT_ENGINE", "dify"), \
             patch("config.DIFY_EXTRACT_FALLBACK", "none"), \
             patch("dify_client.extract_knowledge", side_effect=TimeoutError("dify timeout")), \
             patch("workflow_v4.run_extraction_workflow") as direct_model:
            with self.assertRaisesRegex(TimeoutError, "dify timeout"):
                run_configured_extraction_workflow("正文", "计算机网络", 5)
        direct_model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
