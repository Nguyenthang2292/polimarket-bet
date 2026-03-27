from __future__ import annotations

from src.iching.core.luc_hao_signals import (
    FUNCTION_CATALOG,
    FUNCTION_FILE_OWNERSHIP,
    FUNCTION_OUTPUT_SCHEMA,
    build_structured_luc_hao_signals,
    detect_luc_hop,
    detect_luc_xung,
    detect_tam_hinh,
    detect_tam_hop,
)


def test_function_catalog_contains_ownership_and_schema() -> None:
    functions = {entry["function"] for entry in FUNCTION_CATALOG}
    assert "detect_luc_hop" in functions
    assert "detect_luc_xung" in functions
    assert "detect_tam_hop" in functions
    assert "detect_tam_hinh" in functions
    assert "build_structured_luc_hao_signals" in functions
    assert "detect_tam_hop" in FUNCTION_FILE_OWNERSHIP
    assert "detect_tam_hop" in FUNCTION_OUTPUT_SCHEMA


def test_detect_luc_hop_captures_transition_from_xung_to_hop() -> None:
    result = detect_luc_hop(
        di_chi_6=["ty", "suu", "dan", "ngo", "mui", "than"],
        bien_di_chi_6=["suu", "dan", "mao", "ty", "hoi", "tuat"],
        moving=[True, False, False, False, False, False],
    )
    assert result["is_luc_hop_hexagram"] is False
    assert result["is_luc_hop_bien_hexagram"] is True
    assert "luc_xung_bien_luc_hop" in result["scenario_flags"]
    assert result["dong_hoa_hop_lines"] == [{"line": 1, "from_chi": "ty", "to_chi": "suu"}]


def test_detect_luc_xung_captures_phan_ngam_and_nhat_xung() -> None:
    result = detect_luc_xung(
        di_chi_6=["ty", "dan", "mao", "suu", "hoi", "tuat"],
        bien_di_chi_6=["ngo", "mui", "than", "ty", "suu", "dan"],
        moving=[True, False, False, False, False, False],
        nhat_chi="ngo",
        nguyet_chi="than",
    )
    assert result["is_luc_xung_hexagram"] is False
    assert result["is_luc_xung_bien_hexagram"] is True
    assert "luc_hop_bien_luc_xung" in result["scenario_flags"]
    assert "hao_dong_bien_xung" in result["scenario_flags"]
    assert "nhat_nguyet_xung_hao" in result["scenario_flags"]
    assert result["severity_hint"] == "high"
    assert {"line": 1, "chi": "ty"} in result["nhat_xung_lines"]
    assert {"line": 2, "chi": "dan"} in result["nguyet_xung_lines"]


def test_detect_tam_hop_supports_half_group_and_borrowed_day_branch() -> None:
    result = detect_tam_hop(
        di_chi_6=["dan", "ngo", "suu", "ty", "mao", "thin"],
        nhat_chi="tuat",
    )
    assert "nua_cuc" in result["scenario_flags"]
    assert "muon_nhat_nguyet_thanh_cuc" in result["scenario_flags"]
    half = next(item for item in result["half_groups"] if item["group"] == "dan_ngo_tuat")
    assert half["missing_branch"] == "tuat"
    borrowed = next(item for item in result["borrowed_groups"] if item["group"] == "dan_ngo_tuat")
    assert borrowed["borrowed_from"] == ["nhat_chi"]


def test_detect_tam_hinh_detects_alias_and_time_axis_support() -> None:
    result = detect_tam_hinh(
        di_chi_6=["dan", "ti", "than", "ty", "mao", "ngo"],
        moving=[False, False, False, False, False, True],
        bien_di_chi_6=["dan", "ti", "than", "ty", "mao", "ngo"],
        nhat_chi="dau",
    )
    assert result["y_the_relations"]
    assert result["vo_le_pairs"] == [{"line_a": 4, "line_b": 5, "chi_a": "ty", "chi_b": "mao"}]
    assert 6 in result["tu_hinh_lines"]
    assert 6 in result["tu_hinh_hoa_xuat_chinh_no_lines"]
    assert "nhat_chi" in result["nhat_nguyet_tu_hinh"]
    assert "tu_hinh_hoa_xuat_chinh_no" in result["scenario_flags"]


def test_build_structured_luc_hao_signals_returns_catalog_and_signals() -> None:
    result = build_structured_luc_hao_signals(
        di_chi_6=["ty", "dan", "mao", "suu", "hoi", "tuat"],
        bien_di_chi_6=["ngo", "mui", "than", "ty", "suu", "dan"],
        moving=[True, False, False, False, False, False],
        nhat_chi="ngo",
        nguyet_chi="hoi",
        ngan_label="Phan Ngam",
    )
    assert result["schema_version"] == "1.0.0"
    assert result["function_catalog"]
    assert "signals" in result
    assert "luc_hop" in result["signals"]
    assert "luc_xung" in result["signals"]
    assert "tam_hop" in result["signals"]
    assert "tam_hinh" in result["signals"]
    assert result["signals"]["phan_phuc_ngam"]["label"] == "Phan Ngam"
