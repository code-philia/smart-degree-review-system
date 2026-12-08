import sys

sys.path.insert(0, str(__file__).split("/backend/tests_py")[0] + "/backend")

from scripts.paper_model_bilingual_rules import extract_bilingual_facts


def _ir(lines):
    return {
        "layout": {
            "pages": [{
                "page_index": 0,
                "lines": [{"text": text, "bbox": bbox} for text, bbox in lines],
            }]
        },
        "nodes": [],
    }


def _english_values(lines):
    return extract_bilingual_facts(_ir(lines))["english_keywords"]["values"]


def test_keeps_real_hyphen_when_keyword_wraps():
    assert _english_values([
        ("Key words: Secure Multi-party Computation, Re-", [0, 0, 100, 10]),
        ("verse Multiplication-Friendly Embedding", [0, 20, 200, 30]),
    ])[-1] == "Re-verse Multiplication-Friendly Embedding"
    facts = extract_bilingual_facts(_ir([
        ("Key words: Secure Multi-party Computation, Re-", [0, 0, 100, 10]),
        ("verse Multiplication-Friendly Embedding", [0, 20, 200, 30]),
    ]))
    assert facts["english_keywords"]["match_values"][-1] == "Reverse Multiplication-Friendly Embedding"


def test_discards_overlapping_stray_text_layer():
    assert _english_values([
        ("Key words: Secure Multi-party Computation, Re-", [100, 20, 200, 30]),
        ("Stars", [70, 18, 95, 32]),
        ("verse Multiplication-Friendly Embedding", [0, 40, 200, 50]),
    ])[-1] == "Re-verse Multiplication-Friendly Embedding"


def test_preserves_other_hyphenated_keywords():
    assert _english_values([
        ("Key words: Privacy-preserving Machine Learning, Multi-", [0, 0, 200, 10]),
        ("party Computation", [0, 20, 200, 30]),
    ]) == ["Privacy-preserving Machine Learning", "Multi-party Computation"]


def test_rejoins_out_of_order_keyword_fragments_on_the_same_physical_row():
    assert _english_values([
        ("Quantum Chemistry", [143.695, 676.941, 241.363, 692.949]),
        ("Key words: ", [85.039, 680.037, 143.695, 696.045]),
        (", Multimodal Large Language Models", [291.007, 680.037, 473.983, 696.045]),
        ("II", [301.727, 749.803, 307.721, 758.803]),
    ]) == ["Quantum Chemistry", "Multimodal Large Language Models"]


def test_reads_wrapped_values_after_a_standalone_keyword_label():
    assert _english_values([
        ("Key words:", [80, 100, 140, 112]),
        ("Federated Learning, Backdoor Attack", [80, 124, 320, 136]),
        ("II", [290, 780, 310, 792]),
    ]) == ["Federated Learning", "Backdoor Attack"]


def test_english_semicolon_list_keeps_compact_comma_inside_keyword():
    facts = extract_bilingual_facts(_ir([
        ("Key words: catalysis; chiral compounds;", [80, 100, 470, 112]),
        ("P,N ligands; reaction methods", [80, 124, 420, 136]),
    ]))
    expected = ["catalysis", "chiral compounds", "P,N ligands", "reaction methods"]
    assert facts["english_keywords"]["values"] == expected
    assert facts["english_keywords"]["match_values"] == expected


def test_english_keyword_commas_still_separate_comma_lists_and_spaced_mixed_lists():
    assert _english_values([
        ("Key words: catalysis,chiral compounds,ligands", [80, 100, 470, 112]),
    ]) == ["catalysis", "chiral compounds", "ligands"]
    assert _english_values([
        ("Key words: catalysis; chiral compounds, ligands；reaction methods", [80, 100, 470, 112]),
    ]) == ["catalysis", "chiral compounds", "ligands", "reaction methods"]


def test_node_fallback_recognizes_english_semicolon_list():
    ir = {"nodes": [{"kind": "Paragraph", "text": "Keywords: chiral compounds; C,N ligands"}]}
    assert extract_bilingual_facts(ir)["english_keywords"]["values"] == ["chiral compounds", "C,N ligands"]


def test_a_bare_keyword_label_is_not_a_nonempty_keyword_fact():
    ir = _ir([
        ("Key words: ", [80, 100, 140, 112]),
        ("II", [290, 780, 310, 792]),
    ])
    ir["nodes"] = [{"id": "p", "kind": "Paragraph", "text": "Key words: ", "children": []}]
    facts = extract_bilingual_facts(ir)
    assert facts["english_keywords"] is None


def test_abstracts_stop_before_keyword_rows_and_following_sections():
    facts = extract_bilingual_facts(_ir([
        ("摘要", [80, 80, 120, 92]),
        ("本文提出联邦学习方法。", [80, 104, 320, 116]),
        ("关键词：联邦学习，参数寻址", [80, 128, 320, 140]),
        ("I", [290, 780, 310, 792]),
        ("Abstract", [80, 820, 150, 832]),
        ("We propose a federated learning method.", [80, 844, 420, 856]),
        ("Key words: federated learning, stellar spectroscopy", [80, 868, 430, 880]),
        ("II", [290, 1580, 310, 1592]),
        ("目录", [80, 1620, 120, 1632]),
        ("第1章 绪论", [80, 1644, 320, 1656]),
    ]))
    assert facts["chinese_abstract"] == "本文提出联邦学习方法。"
    assert facts["english_abstract"] == "We propose a federated learning method."


def test_ratio_glyph_after_keyword_label_keeps_wrapped_terms_outside_the_abstract():
    facts = extract_bilingual_facts(_ir([
        ("摘要", [80, 80, 120, 92]),
        ("本文提出论文检测方法。", [80, 104, 320, 116]),
        ("关键词∶ 文档；方法；检测", [80, 128, 320, 140]),
        ("Abstract", [80, 170, 140, 182]),
        ("We present a document verification method.", [80, 195, 420, 207]),
        ("Key words∶ documents; methods;", [80, 220, 430, 232]),
        ("verification", [80, 242, 165, 254]),
    ]))
    assert facts["chinese_abstract"] == "本文提出论文检测方法。"
    assert facts["chinese_keywords"]["values"] == ["文档", "方法", "检测"]
    assert facts["english_abstract"] == "We present a document verification method."
    assert facts["english_keywords"]["values"] == ["documents", "methods", "verification"]


def test_overprinted_keyword_labels_do_not_enter_the_abstract_and_colon_is_optional():
    facts = extract_bilingual_facts(_ir([
        ("摘要", [80, 80, 120, 92]),
        ("本文提出文档检测方法。", [80, 104, 320, 116]),
        ("关键词", [79.8, 127.8, 121.8, 140]),
        ("关键词", [80, 128, 122, 140]),
        ("关键词 方法；文档；检测", [80.2, 128, 320, 140]),
        ("Abstract", [80, 170, 140, 182]),
        ("We present a practical method for checking documents.", [80, 195, 420, 207]),
        ("Keywords  methods, documents, verification", [80, 220, 430, 232]),
    ]))
    assert facts["chinese_abstract"] == "本文提出文档检测方法。"
    assert facts["chinese_keywords"]["values"] == ["方法", "文档", "检测"]
    assert facts["english_abstract"] == "We present a practical method for checking documents."
    assert facts["english_keywords"]["values"] == ["methods", "documents", "verification"]


def test_keyword_like_english_prose_is_not_taken_as_an_unlabelled_list():
    facts = extract_bilingual_facts(_ir([
        ("Abstract", [80, 170, 140, 182]),
        ("Keywords are useful for indexing and search, particularly in online collections.", [80, 195, 420, 207]),
    ]))
    assert facts["english_keywords"] is None
    assert facts["english_abstract"].startswith("Keywords are useful")


def test_reads_colonless_keyword_heading_and_terms_from_an_abstract_continuation_page():
    ir = _ir([
        ("Abstract", [270, 100, 330, 118]),
        ("We present a practical method for checking documents.", [80, 126, 500, 138]),
    ])
    continuation = _ir([
        ("The resulting checks preserve useful structure.", [80, 110, 500, 122]),
        ("Key words", [80, 150, 140, 162]),
        ("document analysis; native text; multilingual", [80, 174, 500, 186]),
        ("comparison", [80, 196, 140, 208]),
        ("II", [290, 780, 310, 792]),
    ])["layout"]["pages"][0]
    ir["layout"]["pages"].append({**continuation, "page_index": 1})
    facts = extract_bilingual_facts(ir)
    assert facts["english_abstract"].endswith("The resulting checks preserve useful structure.")
    assert facts["english_keywords"]["values"] == ["document analysis", "native text", "multilingual comparison"]
    assert facts["locations"]["english_keywords"]["page_number"] == 2


def test_colonless_keyword_heading_cannot_borrow_values_from_the_main_text():
    facts = extract_bilingual_facts(_ir([
        ("Abstract", [270, 100, 330, 118]),
        ("We present a practical method for checking documents.", [80, 126, 500, 138]),
        ("1 Introduction", [80, 170, 190, 187]),
        ("Key words", [80, 215, 140, 227]),
        ("document analysis; native text; multilingual comparison", [80, 239, 500, 251]),
    ]))
    assert facts["english_keywords"] is None


def test_colonless_keyword_heading_does_not_consume_following_prose():
    facts = extract_bilingual_facts(_ir([
        ("Abstract", [270, 100, 330, 118]),
        ("We present a practical method for checking documents.", [80, 126, 500, 138]),
        ("Key words", [80, 150, 140, 162]),
        ("We use evidence from several sources; illustrative cases follow.", [80, 174, 500, 186]),
    ]))
    assert facts["english_keywords"] is None
