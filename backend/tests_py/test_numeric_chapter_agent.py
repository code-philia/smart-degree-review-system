import json

import pytest
from test_numeric_consistency import fixture, n

from scripts import numeric_chapter_agent as agent


def exercise(votes, *, duplicate=False, bad_source=False, calc=False):
    ir, facts, _ = fixture()
    steps = []

    def request(messages):
        prompt, raw = messages[-1]["content"].split("\n输入：\n")
        stage = prompt.split("。")[0].split("/")[-1]
        packet = json.loads(raw)
        steps.append(stage)
        if stage == "plan":
            assert "89.3%" not in raw
            row = {
                "span": "a1",
                "chapter": "ch",
                "subject": "本文模型",
                "condition": "数据集A",
                "metric": "Accuracy",
                "value": "92.5%",
                "query": "Accuracy",
            }
            return {
                "items": [row, dict(row, value="5.3个百分点")] if duplicate else [row]
            }, {}
        assert "无关实验" not in raw
        src = next(key for key, b in packet["sources"].items() if "89.3%" in b["text"])
        if stage == "graph":
            fact = {
                "subject": "本文模型",
                "metric": "Accuracy",
                "value": "89.3%",
                "condition": "数据集A",
                "source": src,
            }
            return {"items": [fact, dict(fact, value="91.1%")]}, {}
        rows = []
        for task in packet["tasks"]:
            assert len(task["facts"]) == 1
            if calc and stage == "review":
                assert task["calculation"]["result"].startswith("1.06")
            row = {
                "id": task["id"],
                "scope": "无法确定" if votes[stage == "review"] == "U" else "同口径",
                "reason": "同一条件下准确率89.3%",
                "observed": ["89.3%"],
                "refs": ["foreign"] if bad_source else [src],
            }
            if calc and stage == "judge":
                row["calc"] = {"op": "ratio", "source": src, "a": "89.3", "b": "84.0"}
            rows.append(row)
        return {"items": rows}, {"input_tokens": 10, "output_tokens": 2}

    result = n.run_numeric(ir, facts, request, verification_mode="chapter_agent")
    assert result["execution_status"] == "completed", result["params"].get("failure")
    return result, steps


def test_chapter_graph_reused_and_source_bound():
    result, steps = exercise("UU", duplicate=True)
    assert steps == ["plan", "graph", "judge", "review"]
    assert result["params"]["chapter_graphs"][0]["observations"] == 1
    assert result["outcome"] == "inconclusive"
    assert not result["findings"]
    assert len(result["params"]["skipped_candidates"]) == 2


def test_confirmed_conflict_has_original_evidence():
    result, steps = exercise("RR")
    assert steps[-1] == "review"
    assert result["outcome"] == "issues_found"
    (finding,) = result["findings"]
    assert finding["severity"] == "warning"
    assert finding["evidence"][0]["page_number"] == 8
    assert "89.3%" in finding["evidence"][0]["quote"]
    assert result["model_usage"] == {"input_tokens": 20, "output_tokens": 4}


@pytest.mark.parametrize(
    "votes,bad_source", [("RU", False), ("UR", False), ("RR", True), ("SS", True)]
)
def test_no_warning_from_unconfirmed_or_foreign_decision(votes, bad_source):
    result, _ = exercise(votes, bad_source=bad_source)
    assert result["outcome"] == "inconclusive"
    assert not result["params"]["coverage"]["complete"]
    assert result["findings"] == []


def test_model_can_ask_for_grounded_calculation():
    result, steps = exercise("UU", calc=True)
    assert steps[-1] == "review"
    assert not result["findings"]
    assert (
        agent.compute(
            {"op": "ratio", "source": "a", "a": "9", "b": "0"}, {"a": {"text": "9 0"}}
        )
        is None
    )
    assert (
        agent.compute(
            {"op": "ratio", "source": "a", "a": "9", "b": "2"}, {"a": {"text": "19 2"}}
        )
        is None
    )


def test_preserve_compound_reading_without_promoting_unbound_values():
    text = "线密度分别为6.6、49和149条/mm，速率降至1/84。"
    context = {
        "sections": [{"section_id": "ch", "title": "试验"}],
        "main_chapter_ids": ["ch"],
        "abstract_spans": [{"id": "a1", "text": text}],
    }
    row = {
        "span": "a1",
        "chapter": "ch",
        "subject": "试样",
        "metric": "线密度",
        "query": "密度",
    }
    claims, skipped = agent.plan(
        context,
        lambda _: {
            "items": [
                dict(row, value=v) for v in ("6.6、49和149条/mm", "1/84", "19条/mm")
            ]
        },
    )
    assert [c["number"] for c in claims] == ["6.6、49和149条/mm", "1/84"]
    assert len(skipped) == 1


def test_support_requires_all_readings_with_multiplicity():
    ir, facts, _ = fixture()
    model = n.source_model(ir)
    ctx = n.structure_context(facts, model)
    model["tables"] = [
        {
            "section_id": "exp",
            "table_id": "t1",
            "page": 8,
            "matrix": [
                ["对象", "成功率"],
                ["A", "100%"],
                ["B", "100%"],
                ["C", "53.2%"],
            ],
        },
        {
            "section_id": "other",
            "table_id": "t2",
            "page": 10,
            "matrix": [["对象", "成功率"], ["D", "100%"]],
        },
    ]
    graph = agent.ChapterGraph("ch", model, ctx)
    tables = [
        k for k, b in graph.sources.items() if b["block_type"] == "StructuredTable"
    ]
    assert len(tables) == 1
    row = {
        "verdict": "S",
        "refs": tables,
        "reason": "三项对应",
        "observed": ["100%", "100%", "53.2%"],
        "scope": "同口径",
    }
    claim = {"number": "100%、100%、53.2%"}
    assert agent.verdict(row, tables, graph, claim)
    graph.sources[tables[0]]["text"] = "A 100% C 53.2%"
    assert not agent.verdict({**row, "refs": tables * 2}, tables, graph, claim)


@pytest.mark.parametrize("reading", ["92.49%", "92.5分", "90～95%"])
def test_no_conflict_for_rounding_units_or_range(reading):
    assert agent.compare_readings("92.5%", [reading]) is None


def test_missing_plan_cannot_be_a_pass():
    ir, facts, _ = fixture()
    result = n.run_numeric(
        ir,
        facts,
        lambda messages: ({"items": []}, {}),
        verification_mode="chapter_agent",
    )
    assert result["outcome"] == "inconclusive"
    assert not result["params"]["coverage"]["complete"]


@pytest.mark.parametrize(
    "abstract,observed",
    [
        ("11～19倍", ["11", "20倍"]),
        ("1/5", ["1/7"]),
        ("1.50kJ/mol", ["1.21kJ/mol"]),
        ("1.2、3和9条/mm", ["1.2", "3", "8条/mm"]),
        ("0.181", ["0.185"]),
        ("90%、90%与75%", ["90%", "90%", "71%"]),
        ("20%降至12%", ["20%", "15%"]),
    ],
)
def test_compare_bound_readings(abstract, observed):
    from types import SimpleNamespace

    graph = SimpleNamespace(sources={"e": {"text": "实验数据：" + "、".join(observed)}})
    claim = {"number": abstract, "text": "结果为" + abstract}
    row = {"refs": ["e"], "scope": "同口径", "reason": "同实验", "observed": observed}
    result = agent.verdict(row, ["e"], graph, claim)
    assert result and result["verdict"] == "R"
    assert agent.confirmed_conflict(result, result)
    assert not agent.confirmed_conflict(result, dict(result, readings=["8"]))
    for override in (
        {"scope": "不同口径"},
        {"scope": "无法确定"},
        {"refs": ["missing"]},
        {"observed": ["44%"]},
    ):
        assert not agent.verdict({**row, **override}, ["e"], graph, claim)


@pytest.mark.parametrize(
    "spec,expected",
    [
        ({"source": "e", "op": "points", "a": "70.2", "b": "68.1"}, "S"),
        ({"source": "e", "op": "points", "a": "70.2", "b": "68.2"}, None),
        ({"source": "unknown", "op": "points", "a": "70.2", "b": "68.1"}, None),
    ],
)
def test_points_from_baseline_and_result(spec, expected):
    from types import SimpleNamespace

    graph = SimpleNamespace(sources={"e": {"text": "基线68.1%，方法70.2%"}})
    claim = {"number": "2.1个百分点", "text": "提高了2.1个百分点"}
    row = {
        "refs": ["e"],
        "scope": "同口径",
        "reason": "同一测试",
        "calc": spec,
        "observed": [],
        "verdict": "R",
    }
    result = agent.verdict(row, ["e"], graph, claim)
    assert (result and result["verdict"]) == expected


def test_bound_value_overrides_model_label_and_preserves_context():
    from types import SimpleNamespace

    text = "指标提高了2.1个百分点。"
    ctx = {
        "sections": [{"section_id": "c", "title": "实验"}],
        "main_chapter_ids": ["c"],
        "abstract_spans": [
            {"id": "a1", "text": "在受控环境下。"},
            {"id": "a2", "text": text},
        ],
    }
    plan = {
        "span": "a2",
        "subject": "系统",
        "metric": "指标",
        "chapter": "c",
        "query": "指标",
        "value": "2.1个百分点",
    }
    claims, _ = agent.plan(ctx, lambda _: {"items": [plan]})
    assert claims[0]["comparison"] == "percentage_points"
    assert claims[0]["context"] == ["在受控环境下。"]
    graph = SimpleNamespace(sources={"e": {"text": "提高2.1个百分点，达到70.2%"}})
    row = {
        "refs": ["e"],
        "scope": "同口径",
        "observed": ["2.1个百分点"],
        "reason": "一致",
        "verdict": "R",
    }
    assert agent.verdict(row, ["e"], graph, claims[0])["verdict"] == "S"
    assert not agent.verdict(dict(row, observed=["70.2%"]), ["e"], graph, claims[0])


def test_incomplete_series_and_uncertain_values_do_not_warn():
    assert agent.compare_readings("3.4%", ["3.41%"]) is None
    assert agent.compare_readings("1/2", ["2/4"]) == "S"
    assert agent.compare_readings("1/2", ["2/0"]) is None
    assert agent.compare_readings("5%～6%", ["6%"]) is None
    assert agent.compare_readings("5%～6%", ["5%", "6%"]) == "S"
    assert agent.compare_readings("5.0MPa", ["5.1mPa"]) is None
    assert agent.compare_readings("5.0MPa", ["温度10℃时6.0MPa"]) is None


def test_reject_old_label_only_and_mask_the_reading():
    from types import SimpleNamespace

    claim = {
        "number": "25.3%",
        "text": "本文性能为25.3 %。",
        "metric": "准确率",
        "method": "模型B",
        "condition": "集合C",
        "context": ["集合C条件下。"],
        "comparison": "absolute",
    }
    masked = agent.blind_claim(claim)
    assert "25.3" not in json.dumps(masked, ensure_ascii=False)
    assert masked["context"] == claim["context"]
    legacy = {
        "verdict": "R",
        "reason": "实际上相同",
        "observed": "35.3%",
        "refs": ["e"],
    }
    assert not agent.verdict(
        legacy, ["e"], SimpleNamespace(sources={"e": {"text": "达到35.3%"}}), claim
    )


@pytest.mark.parametrize(
    "expected,actual,source",
    [
        ("高于20小时", ["高于20小时"], "均高于20小时"),
        ("0.6 eV 降至0.4 eV", ["0.6 eV", "0.4 eV"], "从0.6 eV 进一步降低至0.4 eV"),
        ("3.2分、4.3分", ["3.2分", "4.3分"], "分别为3.2分和4.3分"),
        ("17个", ["17"], "共获得17个结果"),
    ],
)
def test_literal_support(expected, actual, source):
    assert agent.exact_support(expected, actual, [source])
    assert not agent.exact_support(expected, actual, ["无读数"])


def test_no_inference_from_reordered_or_missing_literal():
    assert not agent.exact_support("2.1分、3.2分", ["2.1分", "3.2分"], ["3.2分、2.1分"])
    assert not agent.exact_support("17个", ["17"], ["117个"])
    assert not agent.exact_support("99%以上", ["99%"], ["99%"])
    assert not agent.exact_support("1.2MPa", ["1.2MPa"], ["1.2mPa"])


def test_fraction_with_approximation_and_two_disjoint_sources():
    from types import SimpleNamespace

    graph = SimpleNamespace(
        sources={"a": {"text": "下降至约1/80"}, "b": {"text": "下降至约1/80"}}
    )
    row = {"observed": ["1/80"], "reason": "同样本", "scope": "同口径", "refs": ["a"]}
    c = {"text": "下降至约1/60", "number": "约1/60"}
    a = agent.verdict(row, ["a", "b"], graph, c)
    b = agent.verdict(dict(row, refs=["b"]), ["a", "b"], graph, c)
    assert a["verdict"] == "R" and not agent.confirmed_conflict(a, b)
    assert not agent.verdict(row, ["a"], graph, dict(c, number="约1/79"))


def test_intermediate_condition_is_not_an_endpoint():
    from types import SimpleNamespace

    claim = {"text": "自由状态较固定状态由52.1降至37.5。", "number": "52.1降至37.5"}
    evidence = {
        "e": {"text": "固定状态52.1，约束转动后降到34.7，完全自由后回升至37.5。"}
    }
    row = {
        "reason": "同一指标",
        "refs": ["e"],
        "observed": ["52.1", "34.7"],
        "scope": "同口径",
    }
    assert agent.verdict(row, ["e"], SimpleNamespace(sources=evidence), claim) is None
    assert agent.competing_reading("52.1降至37.5", [evidence["e"]["text"]])
    assert not agent.competing_reading("5%", ["15%或0.5%"])
    assert not agent.competing_reading("11%、11%与20%", ["11%与20%"])


def test_shared_unit_for_percentage_point_differences():
    statement = "分别提升1.8和2.4个百分点"
    for value in ("1.8", "1.8个百分点"):
        assert agent.exact_support("1.8个百分点", [value], [statement])
    assert not agent.exact_support(
        "1.8个百分点", ["1.8"], ["达到1.8%，提高2.4个百分点"]
    )
    assert not agent.exact_support("1.8个百分点", ["1.8"], ["提升11.8和2.4个百分点"])


def test_graph_splits_only_a_truncated_batch_and_preserves_source_ids():
    graph = agent.ChapterGraph.__new__(agent.ChapterGraph)
    graph.sources = {
        s: {"text": "无记录", "section_id": "ch", "page": 1}
        for s in ["e1", "e2", "e3", "e4"]
    }
    graph.titles = {"ch": "实验"}
    claims = [{"id": "d1", "metric": "尺寸", "method": "样品"}]
    keys = {"d1": list(graph.sources)}
    batches = []

    def call(message):
        batch = list(json.loads(message.split("输入：\n")[-1])["sources"])
        batches.append(batch)
        if len(batch) > 2:
            e = ValueError("truncated")
            e.output_truncated = True
            raise e
        return {"items": []}

    graph.build(claims, keys, call)
    assert batches == [["e1", "e2", "e3", "e4"], ["e1", "e2"], ["e3", "e4"]]

    def other(_):
        raise ValueError("other")

    with pytest.raises(ValueError, match="other"):
        graph.build(claims, keys, other)


def test_full_group_literal_matches_separate_readings():
    from types import SimpleNamespace

    graph = SimpleNamespace(sources={"e": {"text": "测得1.5、4和7条/mm"}})
    claim = {"number": "1.5、4和9条/mm", "text": "测得1.5、4和9条/mm"}
    row = {
        "scope": "同口径",
        "observed": ["1.5、4和7条/mm"],
        "reason": "相同样品",
        "refs": ["e"],
    }
    first = agent.verdict(row, ["e"], graph, claim)
    second = agent.verdict(
        dict(row, observed=["1.5", "4", "7条/mm"]), ["e"], graph, claim
    )
    assert agent.confirmed_conflict(first, second)


def test_matching_evidence_in_two_sections_requires_grounded_anchors():
    from types import SimpleNamespace

    graph = SimpleNamespace(
        sources={
            "a": {"text": "在20～30℃测得样品特征值8.7kJ/mol。"},
            "b": {"text": "在20～30℃下样品特征值为8.7kJ/mol。"},
            "c": {"text": "在30～40℃下样品特征值为8.7kJ/mol。"},
        }
    )
    claim = {
        "number": "9.7kJ/mol",
        "text": "样品特征值9.7kJ/mol",
        "metric": "特征值",
        "condition": "20～30℃",
        "chapter": "n1",
    }

    def read(key):
        row = {
            "scope": "同口径",
            "refs": [key],
            "observed": ["8.7kJ/mol"],
            "reason": "相同样品",
        }
        return agent.verdict(row, [key], graph, claim)

    assert agent.confirmed_conflict(read("a"), read("b"))
    assert not agent.confirmed_conflict(read("a"), read("c"))


def test_incomplete_condition_cannot_prove_outcome():
    from types import SimpleNamespace

    text = "当工况达到15%时，振幅开始下降。当工况达到8% 时，"
    assert agent.complete_evidence(text) == "当工况达到15%时，振幅开始下降。"
    graph = SimpleNamespace(sources={"e": {"text": text}})
    row = {"reason": "指标转折点", "refs": ["e"], "scope": "同口径", "observed": ["8%"]}
    assert not agent.verdict(
        row, ["e"], graph, {"number": "8%", "text": "工况8%时振幅开始下降。"}
    )


def test_rounded_complement_is_not_an_inconsistency():
    claim = {"metric": "损失率", "number": "4.97%"}
    assert agent.complementary_rates(claim, ["95.0%"], ["方案保留率为95.0%"])
    assert not agent.complementary_rates(claim, ["95.0%"], ["方案损失率为95.0%"])
    assert not agent.complementary_rates(claim, ["90.0%"], ["方案保留率为90.0%"])


def chapter_fixture():
    model = {
        "blocks": [
            {
                "block_id": str(i),
                "page": i,
                "block_type": "Paragraph",
                "section_id": "c",
                "text": f"仪器设置 {i} Hz",
            }
            for i in range(1, 35)
        ],
        "tables": [],
    }
    ctx = {
        "sections": [
            {"section_id": "c", "title": "实验", "main_chapter_id": "c"},
            {"section_id": "z", "title": "其他实验", "main_chapter_id": "z"},
        ],
        "main_chapter_ids": ["c", "z"],
    }
    claim = {
        "id": "d1",
        "number": "21%",
        "metric": "准确率",
        "method": "测试组",
        "condition": "高温",
        "query": "测试组 准确率",
        "text": "高温测试组准确率21%",
    }
    return model, ctx, claim


def test_entire_chapter_index_and_baseline_across_chunks():
    model, ctx, c = chapter_fixture()
    model["tables"] = [
        {
            "table_id": "t",
            "section_id": "c",
            "caption": "表4.2",
            "page": 45,
            "matrix": [["方法", "准确率"], ["基线", "10%"]]
            + [[str(i), "11%"] for i in range(5)]
            + [["测试组", "21%"]],
        }
    ]
    g = agent.ChapterGraph("c", model, ctx)
    assert len(g.mentions) == 41
    keys = g.search(c)
    assert any("测试组" in g.sources[k]["text"] for k in keys)
    assert any("基线" in g.sources[k]["text"] for k in keys)
    assert set(keys).isdisjoint(g.search(c, exclude=keys))
    assert g.search(c) == keys


def test_other_chapter_is_scoped_and_cannot_establish_conflict():
    model, ctx, c = chapter_fixture()
    model["blocks"].append(
        {
            "block_id": "else",
            "section_id": "z",
            "page": 77,
            "block_type": "Paragraph",
            "text": "测试组准确率21%，其余组15%。",
        }
    )
    g = agent.ChapterGraph("c", model, ctx)
    g.expand_chapters([c], model, ctx)
    key = g.supplements["d1"]
    assert key in g.search(c)
    assert key not in g.search(dict(c, id="d2"))
    row = {"scope": "同口径", "observed": ["15%"], "refs": [key], "reason": "同组"}
    assert not agent.verdict(row, [key], g, c)


@pytest.mark.parametrize(
    "value,observed",
    [
        ("低于0.5 dB", ["0.02 dB", "0.35 dB"]),
        ("40.1%", ["40.12%"]),
        ("100飞秒", ["0.10ps"]),
        ("0.3至0.4秒", ["300ms", "400ms"]),
    ],
)
def test_support_calculations(value, observed):
    assert agent.derived_support(value, observed)


def test_dont_accept_incompatible_bounds_or_units():
    assert not agent.derived_support("低于0.5 dB", ["0.5dB"])
    assert not agent.derived_support("低于0.5 dB", ["0.4%"])
    assert not agent.derived_support("1.1MPa", ["1.1mPa"])


def test_range_requires_explicit_confirmation():
    from types import SimpleNamespace

    graph = SimpleNamespace(
        sources={
            "e": {"text": "分别为12、18、15和21倍。"},
            "s": {"text": "范围12～21倍。"},
        }
    )
    c = {"number": "12～20倍", "text": "范围12～20倍。"}
    row = {
        "scope": "同口径",
        "reason": "条件一致",
        "observed": ["12", "18", "15", "21"],
        "refs": ["e"],
    }
    first = agent.verdict(row, ["e"], graph, c)
    assert not agent.confirmed_conflict(first, first)
    second = agent.verdict(
        dict(row, refs=["e", "s"], observed=["12～21倍"]), ["e", "s"], graph, c
    )
    assert agent.confirmed_conflict(first, second)


def test_judge_truncated_batch_is_split():
    model, ctx, _c = chapter_fixture()
    graph = agent.ChapterGraph("c", model, ctx)
    tasks = [{"id": i, "available": ["e1"]} for i in ("a", "b")]

    def call(msg):
        chunk = json.loads(msg.split("输入：\n")[-1])["tasks"]
        if len(chunk) > 1:
            err = ValueError()
            err.output_truncated = True
            raise err
        return {"items": chunk}

    assert agent.ask_judge(graph, tasks, 0, call) == tasks


@pytest.mark.parametrize("reading", [["36", "136倍"], ["36倍", "136倍"], ["36", "136"]])
def test_wider_summary_not_refuted_by_subset(reading):
    from types import SimpleNamespace

    graph = SimpleNamespace(
        sources={"e": {"text": "分别为36、74、53和136倍。范围36～136倍。"}}
    )
    claim = {"number": "36～146倍", "text": "范围36～146倍"}
    row = {"refs": ["e"], "scope": "同口径", "reason": "同工况", "observed": reading}
    result = agent.verdict(row, ["e"], graph, claim)
    assert not result or result["verdict"] != "R"
    assert not agent.confirmed_conflict(result, result)


def test_shared_units_bound_to_directed_pair():
    v = "0.348 提高至0.451 W·cm⁻²"
    obs = ["0.348 W·cm⁻²", "0.451 W·cm⁻²"]
    assert agent.shared_measurement(v, obs, ["功率密度从0.348提高至0.451 W·cm−2。"])
    for text in [
        "0.348 V提高至0.451 W·cm−2",
        "0.348提高至0.451 W·cm−20",
        "0.348下降至0.451 W·cm−2",
        "10.348提高至0.451 W·cm−2",
    ]:
        assert not agent.shared_measurement(v, obs, [text])


@pytest.mark.parametrize("fix", [True, False])
def test_repair_is_blind_grounded_and_bounded(fix):
    from types import SimpleNamespace

    graph = SimpleNamespace(
        sources={"e": {"text": "100 h后上升120 mV。"}},
        search=lambda *a: [],
        query=lambda *a: [],
        display=lambda ks: {"e": {"text": "100 h后上升120 mV。"}},
        record=lambda *a: None,
        cache={},
    )
    claim = {
        "id": "d1",
        "method": "测试",
        "metric": "实验持续时间",
        "condition": "恒流",
        "text": "测试持续100 h",
        "number": "100 h",
        "comparison": "absolute",
        "context": [],
        "query": "持续时间",
    }
    tasks = []

    def call(prompt):
        t = json.loads(prompt.split("输入：\n")[1])["tasks"][0]
        assert "100" not in str(t)
        tasks.append(t)
        reading = (
            "120 mV"
            if len(tasks) == 1
            else ("100 h" if fix and len(tasks) == 3 else "110 h")
        )
        return {
            "items": [
                {
                    "id": "d1",
                    "refs": ["e"],
                    "scope": "同口径",
                    "reason": "同实验",
                    "observed": [reading],
                }
            ]
        }

    audit = {}
    out = agent.verify_batch(graph, [claim], {"d1": ["e"]}, call, None, audit)
    assert len(tasks) == 3
    assert tasks[1]["feedback"]["code"] == "role"
    assert tasks[2]["feedback"]["code"] == "binding"
    assert audit["d1"] == ["role", "binding", "S" if fix else "binding"]
    assert bool(out) == fix


def test_percentage_feedback_does_not_supply_target():
    from types import SimpleNamespace

    graph = SimpleNamespace(sources={"e": {"text": "压力降至192.9MPa（降幅29.1%）。"}})
    row = {"scope": "同口径", "refs": ["e"], "observed": ["192.9MPa"]}
    for target in ("29.1%", "15.2%"):
        code = agent.rejection_code(
            row, ["e"], graph, {"metric": "峰值压力降低", "number": target}, None
        )
        assert code == "relative"
        assert target not in agent.REPAIR[code]
    assert (
        agent.rejection_code(
            row, ["e"], graph, {"metric": "峰值压力降低", "number": "50MPa"}, None
        )
        == "format"
    )
