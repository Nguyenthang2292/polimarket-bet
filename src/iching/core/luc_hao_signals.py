"""
Structured Luc Hao pattern detectors for downstream LLM consumers.

This module focuses on converting rule-like knowledge to explicit, machine-readable
signals so model layers do not need to infer from long prose.
"""

from __future__ import annotations

from typing import Any

from src.iching.core.tables import CHI_ORDER, LUC_HOP, LUC_XUNG

_SNAKE_CHI = CHI_ORDER[5]

_CHI_ALIASES: dict[str, str] = {
    "ti": _SNAKE_CHI,
    "tị": _SNAKE_CHI,
    "tỵ": _SNAKE_CHI,
    "tá»‹": _SNAKE_CHI,
}
for _chi in CHI_ORDER:
    _CHI_ALIASES[_chi.lower()] = _chi

_TAM_HOP_GROUPS: dict[str, dict[str, Any]] = {
    "than_ty_thin": {
        "branches": ("than", "ty", "thin"),
        "middle_branch": "ty",
        "element": "thuy",
    },
    "ti_dau_suu": {
        "branches": (_SNAKE_CHI, "dau", "suu"),
        "middle_branch": "dau",
        "element": "kim",
    },
    "dan_ngo_tuat": {
        "branches": ("dan", "ngo", "tuat"),
        "middle_branch": "ngo",
        "element": "hoa",
    },
    "hoi_mao_mui": {
        "branches": ("hoi", "mao", "mui"),
        "middle_branch": "mao",
        "element": "moc",
    },
}

_TAM_HINH_Y_THE_EDGES: tuple[tuple[str, str, str], ...] = (
    ("dan", _SNAKE_CHI, "dan_hinh_ti"),
    (_SNAKE_CHI, "than", "ti_hinh_than"),
    ("than", "dan", "than_hinh_dan"),
)
_TAM_HINH_VO_LE: tuple[str, str] = ("ty", "mao")
_TAM_HINH_VO_AN: tuple[str, str, str] = ("suu", "tuat", "mui")
_TAM_HINH_TU_HINH: frozenset[str] = frozenset({"thin", "ngo", "dau", "hoi"})

FUNCTION_OUTPUT_SCHEMA: dict[str, dict[str, Any]] = {
    "detect_luc_hop": {
        "version": "v1",
        "fields": [
            "is_luc_hop_hexagram",
            "is_luc_hop_bien_hexagram",
            "opposite_pairs",
            "all_pairs",
            "dong_hoa_hop_lines",
            "scenario_flags",
        ],
    },
    "detect_luc_xung": {
        "version": "v1",
        "fields": [
            "is_luc_xung_hexagram",
            "is_luc_xung_bien_hexagram",
            "opposite_pairs",
            "all_pairs",
            "phan_ngam_lines",
            "nhat_xung_lines",
            "nguyet_xung_lines",
            "scenario_flags",
            "severity_hint",
        ],
    },
    "detect_tam_hop": {
        "version": "v1",
        "fields": [
            "full_groups",
            "half_groups",
            "borrowed_groups",
            "scenario_flags",
        ],
    },
    "detect_tam_hinh": {
        "version": "v1",
        "fields": [
            "y_the_relations",
            "vo_le_pairs",
            "vo_an_group",
            "tu_hinh_lines",
            "tu_hinh_hoa_xuat_chinh_no_lines",
            "nhat_nguyet_tu_hinh",
            "scenario_flags",
        ],
    },
    "build_structured_luc_hao_signals": {
        "version": "v1",
        "fields": [
            "schema_version",
            "function_catalog",
            "inputs",
            "signals",
        ],
    },
}

FUNCTION_FILE_OWNERSHIP: dict[str, list[str]] = {
    "detect_luc_hop": [
        "src/iching/knowledge/luc-hao/reference/18-luc-hop.md",
        "src/iching/knowledge/luc-hao/reference/02-dia-chi.md",
    ],
    "detect_luc_xung": [
        "src/iching/knowledge/luc-hao/reference/20-luc-xung.md",
        "src/iching/knowledge/luc-hao/reference/14-nhat-than.md",
        "src/iching/knowledge/luc-hao/reference/22-phan-ngam-phuc-ngam.md",
    ],
    "detect_tam_hop": [
        "src/iching/knowledge/luc-hao/reference/19-tam-hop-cuc.md",
        "src/iching/knowledge/luc-hao/reference/02-dia-chi.md",
    ],
    "detect_tam_hinh": [
        "src/iching/knowledge/luc-hao/reference/21-tam-hinh.md",
        "src/iching/knowledge/luc-hao/reference/02-dia-chi.md",
    ],
    "build_structured_luc_hao_signals": [
        "src/iching/knowledge/luc-hao/01a-spine.md",
        "src/iching/knowledge/luc-hao/01c-l3-modifiers.md",
    ],
}

FUNCTION_CATALOG: list[dict[str, Any]] = [
    {
        "function": fn,
        "output_schema": FUNCTION_OUTPUT_SCHEMA[fn],
        "owned_by_files": FUNCTION_FILE_OWNERSHIP[fn],
    }
    for fn in (
        "detect_luc_hop",
        "detect_luc_xung",
        "detect_tam_hop",
        "detect_tam_hinh",
        "build_structured_luc_hao_signals",
    )
]


def _normalize_chi(chi: str, field_name: str) -> str:
    key = chi.strip().lower()
    if key in _CHI_ALIASES:
        return _CHI_ALIASES[key]
    raise ValueError(f"Unsupported dia chi {chi!r} in {field_name}")


def _normalize_chi_list(values: list[str], field_name: str) -> list[str]:
    return [_normalize_chi(value, field_name) for value in values]


def _normalize_optional_chi(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    return _normalize_chi(value, field_name)


def _assert_six(values: list[Any], field_name: str) -> None:
    if len(values) != 6:
        raise ValueError(f"{field_name} must contain exactly 6 items")


def _line_pair(line_a: int, line_b: int, chi_a: str, chi_b: str) -> dict[str, Any]:
    return {
        "line_a": line_a,
        "line_b": line_b,
        "chi_a": chi_a,
        "chi_b": chi_b,
    }


def _find_opposite_pairs(di_chi_6: list[str], relation_map: dict[str, str]) -> list[dict[str, Any]]:
    pairs: list[dict[str, Any]] = []
    for i in range(3):
        j = i + 3
        if relation_map.get(di_chi_6[i]) == di_chi_6[j]:
            pairs.append(_line_pair(i + 1, j + 1, di_chi_6[i], di_chi_6[j]))
    return pairs


def _find_all_pairs(di_chi_6: list[str], relation_map: dict[str, str]) -> list[dict[str, Any]]:
    pairs: list[dict[str, Any]] = []
    for i in range(6):
        for j in range(i + 1, 6):
            if relation_map.get(di_chi_6[i]) == di_chi_6[j]:
                pairs.append(_line_pair(i + 1, j + 1, di_chi_6[i], di_chi_6[j]))
    return pairs


def _is_hexagram_relation(di_chi_6: list[str], relation_map: dict[str, str]) -> bool:
    return len(_find_opposite_pairs(di_chi_6, relation_map)) == 3


def detect_luc_hop(
    di_chi_6: list[str],
    bien_di_chi_6: list[str] | None = None,
    moving: list[bool] | None = None,
) -> dict[str, Any]:
    _assert_six(di_chi_6, "di_chi_6")
    normalized = _normalize_chi_list(di_chi_6, "di_chi_6")

    normalized_bien: list[str] | None = None
    if bien_di_chi_6 is not None:
        _assert_six(bien_di_chi_6, "bien_di_chi_6")
        normalized_bien = _normalize_chi_list(bien_di_chi_6, "bien_di_chi_6")

    if moving is not None:
        _assert_six(moving, "moving")

    opposite_pairs = _find_opposite_pairs(normalized, LUC_HOP)
    all_pairs = _find_all_pairs(normalized, LUC_HOP)
    is_hop = len(opposite_pairs) == 3
    is_bien_hop = bool(normalized_bien and _is_hexagram_relation(normalized_bien, LUC_HOP))

    dong_hoa_hop_lines: list[dict[str, Any]] = []
    if normalized_bien is not None and moving is not None:
        for idx in range(6):
            if moving[idx] and LUC_HOP.get(normalized[idx]) == normalized_bien[idx]:
                dong_hoa_hop_lines.append(
                    {
                        "line": idx + 1,
                        "from_chi": normalized[idx],
                        "to_chi": normalized_bien[idx],
                    }
                )

    scenario_flags: list[str] = []
    if is_hop:
        scenario_flags.append("que_gap_luc_hop")
    if normalized_bien is not None and _is_hexagram_relation(normalized, LUC_XUNG) and is_bien_hop:
        scenario_flags.append("luc_xung_bien_luc_hop")
    if normalized_bien is not None and is_hop and is_bien_hop:
        scenario_flags.append("luc_hop_bien_luc_hop")
    if dong_hoa_hop_lines:
        scenario_flags.append("hao_dong_cung_bien_hao_tuong_hop")

    return {
        "is_luc_hop_hexagram": is_hop,
        "is_luc_hop_bien_hexagram": is_bien_hop,
        "opposite_pairs": opposite_pairs,
        "all_pairs": all_pairs,
        "dong_hoa_hop_lines": dong_hoa_hop_lines,
        "scenario_flags": scenario_flags,
    }


def detect_luc_xung(
    di_chi_6: list[str],
    bien_di_chi_6: list[str] | None = None,
    moving: list[bool] | None = None,
    nhat_chi: str | None = None,
    nguyet_chi: str | None = None,
) -> dict[str, Any]:
    _assert_six(di_chi_6, "di_chi_6")
    normalized = _normalize_chi_list(di_chi_6, "di_chi_6")

    normalized_bien: list[str] | None = None
    if bien_di_chi_6 is not None:
        _assert_six(bien_di_chi_6, "bien_di_chi_6")
        normalized_bien = _normalize_chi_list(bien_di_chi_6, "bien_di_chi_6")

    if moving is not None:
        _assert_six(moving, "moving")

    normalized_nhat = _normalize_optional_chi(nhat_chi, "nhat_chi")
    normalized_nguyet = _normalize_optional_chi(nguyet_chi, "nguyet_chi")

    opposite_pairs = _find_opposite_pairs(normalized, LUC_XUNG)
    all_pairs = _find_all_pairs(normalized, LUC_XUNG)
    is_xung = len(opposite_pairs) == 3
    is_bien_xung = bool(normalized_bien and _is_hexagram_relation(normalized_bien, LUC_XUNG))

    phan_ngam_lines: list[dict[str, Any]] = []
    if normalized_bien is not None and moving is not None:
        for idx in range(6):
            if moving[idx] and LUC_XUNG.get(normalized[idx]) == normalized_bien[idx]:
                phan_ngam_lines.append(
                    {
                        "line": idx + 1,
                        "from_chi": normalized[idx],
                        "to_chi": normalized_bien[idx],
                    }
                )

    nhat_xung_lines: list[dict[str, Any]] = []
    if normalized_nhat is not None:
        for idx, chi in enumerate(normalized):
            if LUC_XUNG.get(normalized_nhat) == chi:
                nhat_xung_lines.append({"line": idx + 1, "chi": chi})

    nguyet_xung_lines: list[dict[str, Any]] = []
    if normalized_nguyet is not None:
        for idx, chi in enumerate(normalized):
            if LUC_XUNG.get(normalized_nguyet) == chi:
                nguyet_xung_lines.append({"line": idx + 1, "chi": chi})

    scenario_flags: list[str] = []
    if is_xung:
        scenario_flags.append("que_luc_xung")
    if normalized_bien is not None and _is_hexagram_relation(normalized, LUC_HOP) and is_bien_xung:
        scenario_flags.append("luc_hop_bien_luc_xung")
    if normalized_bien is not None and is_xung and is_bien_xung:
        scenario_flags.append("luc_xung_bien_luc_xung")
    if phan_ngam_lines:
        scenario_flags.append("hao_dong_bien_xung")
    if nhat_xung_lines or nguyet_xung_lines:
        scenario_flags.append("nhat_nguyet_xung_hao")

    if "luc_xung_bien_luc_xung" in scenario_flags:
        severity_hint = "very_high"
    elif "luc_hop_bien_luc_xung" in scenario_flags or (all_pairs and nhat_xung_lines):
        severity_hint = "high"
    elif phan_ngam_lines or nguyet_xung_lines:
        severity_hint = "medium_high"
    else:
        severity_hint = "neutral"

    return {
        "is_luc_xung_hexagram": is_xung,
        "is_luc_xung_bien_hexagram": is_bien_xung,
        "opposite_pairs": opposite_pairs,
        "all_pairs": all_pairs,
        "phan_ngam_lines": phan_ngam_lines,
        "nhat_xung_lines": nhat_xung_lines,
        "nguyet_xung_lines": nguyet_xung_lines,
        "scenario_flags": scenario_flags,
        "severity_hint": severity_hint,
    }


def detect_tam_hop(
    di_chi_6: list[str],
    nhat_chi: str | None = None,
    nguyet_chi: str | None = None,
) -> dict[str, Any]:
    _assert_six(di_chi_6, "di_chi_6")
    normalized = _normalize_chi_list(di_chi_6, "di_chi_6")
    normalized_nhat = _normalize_optional_chi(nhat_chi, "nhat_chi")
    normalized_nguyet = _normalize_optional_chi(nguyet_chi, "nguyet_chi")

    full_groups: list[dict[str, Any]] = []
    half_groups: list[dict[str, Any]] = []
    borrowed_groups: list[dict[str, Any]] = []

    for group_name, group in _TAM_HOP_GROUPS.items():
        branches = set(group["branches"])
        present_lines = [
            idx + 1
            for idx, chi in enumerate(normalized)
            if chi in branches
        ]
        present_branches = {normalized[idx - 1] for idx in present_lines}
        missing_branches = sorted(branches - present_branches)
        has_middle = group["middle_branch"] in present_branches

        if len(present_lines) == 3:
            full_groups.append(
                {
                    "group": group_name,
                    "element": group["element"],
                    "lines": present_lines,
                    "branches": [normalized[idx - 1] for idx in present_lines],
                }
            )
            continue

        if len(present_lines) == 2 and has_middle:
            missing_branch = missing_branches[0]
            half_info = {
                "group": group_name,
                "element": group["element"],
                "lines": present_lines,
                "branches": [normalized[idx - 1] for idx in present_lines],
                "missing_branch": missing_branch,
            }
            half_groups.append(half_info)

            borrowed_from: list[str] = []
            if normalized_nhat == missing_branch:
                borrowed_from.append("nhat_chi")
            if normalized_nguyet == missing_branch:
                borrowed_from.append("nguyet_chi")

            if borrowed_from:
                borrowed_groups.append(
                    {
                        **half_info,
                        "borrowed_from": borrowed_from,
                    }
                )

    scenario_flags: list[str] = []
    if full_groups:
        scenario_flags.append("thanh_cuc_day_du")
    if half_groups:
        scenario_flags.append("nua_cuc")
    if borrowed_groups:
        scenario_flags.append("muon_nhat_nguyet_thanh_cuc")

    return {
        "full_groups": full_groups,
        "half_groups": half_groups,
        "borrowed_groups": borrowed_groups,
        "scenario_flags": scenario_flags,
    }


def detect_tam_hinh(
    di_chi_6: list[str],
    moving: list[bool] | None = None,
    bien_di_chi_6: list[str] | None = None,
    nhat_chi: str | None = None,
    nguyet_chi: str | None = None,
) -> dict[str, Any]:
    _assert_six(di_chi_6, "di_chi_6")
    normalized = _normalize_chi_list(di_chi_6, "di_chi_6")

    normalized_bien: list[str] | None = None
    if bien_di_chi_6 is not None:
        _assert_six(bien_di_chi_6, "bien_di_chi_6")
        normalized_bien = _normalize_chi_list(bien_di_chi_6, "bien_di_chi_6")

    if moving is not None:
        _assert_six(moving, "moving")

    normalized_nhat = _normalize_optional_chi(nhat_chi, "nhat_chi")
    normalized_nguyet = _normalize_optional_chi(nguyet_chi, "nguyet_chi")

    y_the_relations: list[dict[str, Any]] = []
    for chi_a, chi_b, relation in _TAM_HINH_Y_THE_EDGES:
        lines_a = [idx + 1 for idx, chi in enumerate(normalized) if chi == chi_a]
        lines_b = [idx + 1 for idx, chi in enumerate(normalized) if chi == chi_b]
        for line_a in lines_a:
            for line_b in lines_b:
                if line_a == line_b:
                    continue
                y_the_relations.append(
                    {
                        "relation": relation,
                        "line_a": line_a,
                        "line_b": line_b,
                        "chi_a": chi_a,
                        "chi_b": chi_b,
                    }
                )

    vo_le_pairs: list[dict[str, Any]] = []
    lines_ty = [idx + 1 for idx, chi in enumerate(normalized) if chi == _TAM_HINH_VO_LE[0]]
    lines_mao = [idx + 1 for idx, chi in enumerate(normalized) if chi == _TAM_HINH_VO_LE[1]]
    for line_ty in lines_ty:
        for line_mao in lines_mao:
            vo_le_pairs.append(
                _line_pair(line_ty, line_mao, _TAM_HINH_VO_LE[0], _TAM_HINH_VO_LE[1])
            )

    vo_an_lines = [
        idx + 1
        for idx, chi in enumerate(normalized)
        if chi in _TAM_HINH_VO_AN
    ]
    vo_an_group: dict[str, Any] | None = None
    if len(vo_an_lines) >= 2:
        vo_an_group = {
            "lines": vo_an_lines,
            "branches": [normalized[idx - 1] for idx in vo_an_lines],
        }

    tu_hinh_lines = [
        idx + 1
        for idx, chi in enumerate(normalized)
        if chi in _TAM_HINH_TU_HINH
    ]

    tu_hinh_hoa_xuat_chinh_no_lines: list[int] = []
    if moving is not None and normalized_bien is not None:
        for idx in range(6):
            if moving[idx] and normalized[idx] in _TAM_HINH_TU_HINH and normalized_bien[idx] == normalized[idx]:
                tu_hinh_hoa_xuat_chinh_no_lines.append(idx + 1)

    nhat_nguyet_tu_hinh: list[str] = []
    if normalized_nhat in _TAM_HINH_TU_HINH:
        nhat_nguyet_tu_hinh.append("nhat_chi")
    if normalized_nguyet in _TAM_HINH_TU_HINH:
        nhat_nguyet_tu_hinh.append("nguyet_chi")

    scenario_flags: list[str] = []
    if y_the_relations or vo_le_pairs or vo_an_group is not None or tu_hinh_lines:
        scenario_flags.append("tam_hinh_present")
    if len(y_the_relations) >= 2 or (vo_an_group is not None and len(vo_an_group["lines"]) == 3):
        scenario_flags.append("tam_hinh_strong")
    if nhat_nguyet_tu_hinh:
        scenario_flags.append("thin_ngo_dau_hoi_xuat_hien_o_nhat_nguyet")
    if tu_hinh_hoa_xuat_chinh_no_lines:
        scenario_flags.append("tu_hinh_hoa_xuat_chinh_no")

    return {
        "y_the_relations": y_the_relations,
        "vo_le_pairs": vo_le_pairs,
        "vo_an_group": vo_an_group,
        "tu_hinh_lines": tu_hinh_lines,
        "tu_hinh_hoa_xuat_chinh_no_lines": tu_hinh_hoa_xuat_chinh_no_lines,
        "nhat_nguyet_tu_hinh": nhat_nguyet_tu_hinh,
        "scenario_flags": scenario_flags,
    }


def build_structured_luc_hao_signals(
    di_chi_6: list[str],
    bien_di_chi_6: list[str],
    moving: list[bool],
    nhat_chi: str | None = None,
    nguyet_chi: str | None = None,
    ngan_label: str | None = None,
) -> dict[str, Any]:
    _assert_six(di_chi_6, "di_chi_6")
    _assert_six(bien_di_chi_6, "bien_di_chi_6")
    _assert_six(moving, "moving")

    normalized = _normalize_chi_list(di_chi_6, "di_chi_6")
    normalized_bien = _normalize_chi_list(bien_di_chi_6, "bien_di_chi_6")
    normalized_nhat = _normalize_optional_chi(nhat_chi, "nhat_chi")
    normalized_nguyet = _normalize_optional_chi(nguyet_chi, "nguyet_chi")

    luc_hop = detect_luc_hop(
        di_chi_6=normalized,
        bien_di_chi_6=normalized_bien,
        moving=moving,
    )
    luc_xung = detect_luc_xung(
        di_chi_6=normalized,
        bien_di_chi_6=normalized_bien,
        moving=moving,
        nhat_chi=normalized_nhat,
        nguyet_chi=normalized_nguyet,
    )
    tam_hop = detect_tam_hop(
        di_chi_6=normalized,
        nhat_chi=normalized_nhat,
        nguyet_chi=normalized_nguyet,
    )
    tam_hinh = detect_tam_hinh(
        di_chi_6=normalized,
        moving=moving,
        bien_di_chi_6=normalized_bien,
        nhat_chi=normalized_nhat,
        nguyet_chi=normalized_nguyet,
    )

    return {
        "schema_version": "1.0.0",
        "function_catalog": FUNCTION_CATALOG,
        "inputs": {
            "di_chi_6": normalized,
            "bien_di_chi_6": normalized_bien,
            "moving_lines": [idx + 1 for idx, is_moving in enumerate(moving) if is_moving],
            "nhat_chi": normalized_nhat,
            "nguyet_chi": normalized_nguyet,
        },
        "signals": {
            "luc_hop": luc_hop,
            "luc_xung": luc_xung,
            "tam_hop": tam_hop,
            "tam_hinh": tam_hinh,
            "phan_phuc_ngam": {
                "label": ngan_label,
                "owned_by_files": [
                    "src/iching/knowledge/luc-hao/reference/22-phan-ngam-phuc-ngam.md"
                ],
            },
        },
    }
