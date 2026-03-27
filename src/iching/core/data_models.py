"""
Data models for I Ching result extraction.
"""

from dataclasses import dataclass
from typing import Any, List, Optional


@dataclass(frozen=True)
class HaoInfo:
    """Information for one line (hao) in a hexagram."""

    hao: int
    luc_than: str
    can_chi: str
    luc_thu: Optional[str] = None
    is_dong: bool = False
    phuc_than: Optional[str] = None
    # ── Sức mạnh hào ─────────────────────────────────────────────────
    vuong_suy: Optional[str] = None   # "vuong"|"tuong"|"huu"|"tu"|"tu_"
    ts_ngay: Optional[str] = None     # 12 trạng thái tại nhật thần
    ts_thang: Optional[str] = None    # 12 trạng thái tại nguyệt lệnh


@dataclass(frozen=True)
class IChingResult:
    """Structured result returned by local I Ching builder."""

    nhat_than: str
    nguyet_lenh: str
    que_trai: List[HaoInfo]
    que_phai: List[HaoInfo]
    the_vi_tri: Optional[int]
    ung_vi_tri: Optional[int]
    tk_vi_tri: Optional[List[int]] = None
    tk_vi_tri_trai: Optional[List[int]] = None

    # Analysis labels
    que_phai_cung_label: Optional[str] = None
    que_trai_cung_label: Optional[str] = None
    que_phai_xung_label: Optional[str] = None
    que_trai_xung_label: Optional[str] = None
    que_phai_hop_label: Optional[str] = None
    que_trai_hop_label: Optional[str] = None
    ngan_label: Optional[str] = None
    structured_signals: Optional[dict[str, Any]] = None

    def __post_init__(self) -> None:
        if not self.nhat_than.strip():
            raise ValueError("nhat_than must be a non-empty string")

        if not self.nguyet_lenh.strip():
            raise ValueError("nguyet_lenh must be a non-empty string")

        if len(self.que_trai) > 6:
            raise ValueError(f"que_trai must have at most 6 HaoInfo, got {len(self.que_trai)}")

        for hao_info in self.que_trai:
            if hao_info.hao < 1 or hao_info.hao > 6:
                raise ValueError(f"que_trai: HaoInfo.hao must be an integer in range 1-6, got {hao_info.hao}")

        hao_nums_trai = [h.hao for h in self.que_trai]
        if len(set(hao_nums_trai)) != len(hao_nums_trai):
            raise ValueError("que_trai must not contain duplicate hao numbers")

        if len(self.que_phai) > 6:
            raise ValueError(f"que_phai must have at most 6 HaoInfo, got {len(self.que_phai)}")

        for hao_info in self.que_phai:
            if hao_info.hao < 1 or hao_info.hao > 6:
                raise ValueError(f"que_phai: HaoInfo.hao must be an integer in range 1-6, got {hao_info.hao}")

        hao_nums_phai = [h.hao for h in self.que_phai]
        if len(set(hao_nums_phai)) != len(hao_nums_phai):
            raise ValueError("que_phai must not contain duplicate hao numbers")

        if self.the_vi_tri is not None and (self.the_vi_tri < 1 or self.the_vi_tri > 6):
            raise ValueError(f"the_vi_tri must be None or an integer in range 1-6, got {self.the_vi_tri}")

        if self.ung_vi_tri is not None and (self.ung_vi_tri < 1 or self.ung_vi_tri > 6):
            raise ValueError(f"ung_vi_tri must be None or an integer in range 1-6, got {self.ung_vi_tri}")

        if self.tk_vi_tri is not None:
            for idx, vi_tri in enumerate(self.tk_vi_tri):
                if vi_tri < 1 or vi_tri > 6:
                    raise ValueError(f"tk_vi_tri[{idx}] must be an integer in range 1-6, got {vi_tri}")

        if self.tk_vi_tri_trai is not None:
            for idx, vi_tri in enumerate(self.tk_vi_tri_trai):
                if vi_tri < 1 or vi_tri > 6:
                    raise ValueError(f"tk_vi_tri_trai[{idx}] must be an integer in range 1-6, got {vi_tri}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "nhat_than": self.nhat_than,
            "nguyet_lenh": self.nguyet_lenh,
            "que_trai": [
                {
                    "hao": h.hao,
                    "luc_than": h.luc_than,
                    "can_chi": h.can_chi,
                    "is_dong": h.is_dong,
                    "phuc_than": h.phuc_than,
                    "luc_thu": h.luc_thu,
                    "vuong_suy": h.vuong_suy,
                    "ts_ngay": h.ts_ngay,
                    "ts_thang": h.ts_thang,
                }
                for h in self.que_trai
            ],
            "que_phai": [
                {
                    "hao": h.hao,
                    "luc_than": h.luc_than,
                    "can_chi": h.can_chi,
                    "luc_thu": h.luc_thu,
                    "is_dong": h.is_dong,
                    "vuong_suy": h.vuong_suy,
                    "ts_ngay": h.ts_ngay,
                    "ts_thang": h.ts_thang,
                }
                for h in self.que_phai
            ],
            "the_vi_tri": self.the_vi_tri,
            "ung_vi_tri": self.ung_vi_tri,
            "tk_vi_tri": self.tk_vi_tri,
            "tk_vi_tri_trai": self.tk_vi_tri_trai,
            "que_phai_cung_label": self.que_phai_cung_label,
            "que_trai_cung_label": self.que_trai_cung_label,
            "que_phai_xung_label": self.que_phai_xung_label,
            "que_trai_xung_label": self.que_trai_xung_label,
            "que_phai_hop_label": self.que_phai_hop_label,
            "que_trai_hop_label": self.que_trai_hop_label,
            "ngan_label": self.ngan_label,
            "structured_signals": self.structured_signals,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "IChingResult":
        que_trai = [
            HaoInfo(
                hao=int(h["hao"]),
                luc_than=h["luc_than"],
                can_chi=h["can_chi"],
                luc_thu=h.get("luc_thu"),
                is_dong=h.get("is_dong", False),
                phuc_than=h.get("phuc_than"),
                vuong_suy=h.get("vuong_suy"),
                ts_ngay=h.get("ts_ngay"),
                ts_thang=h.get("ts_thang"),
            )
            for h in data.get("que_trai", [])
        ]

        que_phai = [
            HaoInfo(
                hao=int(h["hao"]),
                luc_than=h["luc_than"],
                can_chi=h["can_chi"],
                luc_thu=h.get("luc_thu"),
                is_dong=h.get("is_dong", False),
                vuong_suy=h.get("vuong_suy"),
                ts_ngay=h.get("ts_ngay"),
                ts_thang=h.get("ts_thang"),
            )
            for h in data.get("que_phai", [])
        ]

        nhat_than_raw = data["nhat_than"]
        nguyet_lenh_raw = data["nguyet_lenh"]

        if not isinstance(nhat_than_raw, str):
            raise TypeError("nhat_than must be a string")
        if not isinstance(nguyet_lenh_raw, str):
            raise TypeError("nguyet_lenh must be a string")

        nhat_than = nhat_than_raw
        nguyet_lenh = nguyet_lenh_raw

        if not nhat_than:
            raise ValueError("nhat_than is required and cannot be empty")
        if not nguyet_lenh:
            raise ValueError("nguyet_lenh is required and cannot be empty")

        the_vi_tri = data.get("the_vi_tri")
        if the_vi_tri is not None:
            the_vi_tri = int(the_vi_tri)

        ung_vi_tri = data.get("ung_vi_tri")
        if ung_vi_tri is not None:
            ung_vi_tri = int(ung_vi_tri)

        tk_vi_tri = data.get("tk_vi_tri")
        if tk_vi_tri is not None:
            tk_vi_tri = [int(v) for v in tk_vi_tri]

        tk_vi_tri_trai = data.get("tk_vi_tri_trai")
        if tk_vi_tri_trai is not None:
            tk_vi_tri_trai = [int(v) for v in tk_vi_tri_trai]

        return cls(
            nhat_than=nhat_than,
            nguyet_lenh=nguyet_lenh,
            que_trai=que_trai,
            que_phai=que_phai,
            the_vi_tri=the_vi_tri,
            ung_vi_tri=ung_vi_tri,
            tk_vi_tri=tk_vi_tri,
            tk_vi_tri_trai=tk_vi_tri_trai,
            que_phai_cung_label=data.get("que_phai_cung_label"),
            que_trai_cung_label=data.get("que_trai_cung_label"),
            que_phai_xung_label=data.get("que_phai_xung_label"),
            que_trai_xung_label=data.get("que_trai_xung_label"),
            que_phai_hop_label=data.get("que_phai_hop_label"),
            que_trai_hop_label=data.get("que_trai_hop_label"),
            ngan_label=data.get("ngan_label"),
            structured_signals=data.get("structured_signals"),
        )
