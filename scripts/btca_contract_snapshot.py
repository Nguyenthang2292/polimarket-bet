from __future__ import annotations

import argparse
import ast
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
@dataclass(slots=True)
class SnapshotSummary:
    before_method_count: int
    after_method_count: int
    missing_methods_in_after: list[str]
    before_field_count: int
    after_field_count: int
    missing_fields_in_after: list[str]
    before_emit_signature_count: int
    after_emit_signature_count: int
    missing_emit_signatures_in_after: list[str]
    before_widget_tag_count: int
    after_widget_tag_count: int
    missing_widget_tags_in_after: list[str]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _parse(path: Path) -> ast.Module:
    return ast.parse(_read(path), filename=str(path))


def _find_class(tree: ast.Module, class_name: str) -> ast.ClassDef | None:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return node
    return None


def _collect_methods(class_node: ast.ClassDef | None) -> set[str]:
    if class_node is None:
        return set()
    methods: set[str] = set()
    for node in class_node.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            methods.add(node.name)
    return methods


def _collect_self_fields_from_init(class_node: ast.ClassDef | None) -> set[str]:
    if class_node is None:
        return set()
    fields: set[str] = set()
    init_node: ast.FunctionDef | None = None
    for node in class_node.body:
        if isinstance(node, ast.FunctionDef) and node.name == "__init__":
            init_node = node
            break
    if init_node is None:
        return fields

    for node_any in ast.walk(init_node):
        if isinstance(node_any, ast.Assign):
            targets = node_any.targets
        elif isinstance(node_any, ast.AnnAssign):
            targets = [node_any.target]
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self":
                fields.add(target.attr)
    return fields


def _collect_emit_signatures(paths: list[Path]) -> set[str]:
    signatures: set[str] = set()
    for path in paths:
        if not path.exists():
            continue
        tree = _parse(path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)):
                continue
            if not (func.value.id == "self" and func.attr == "_emit_runtime"):
                continue
            if not node.args:
                continue
            payload = node.args[0]
            if not isinstance(payload, ast.Dict):
                continue
            keys: list[str] = []
            event_type = "<unknown>"
            for key_node in payload.keys:
                if isinstance(key_node, ast.Constant) and isinstance(key_node.value, str):
                    key_name = key_node.value
                    keys.append(key_name)
                    if key_name == "type":
                        value_node = payload.values[payload.keys.index(key_node)]
                        if isinstance(value_node, ast.Constant) and isinstance(value_node.value, str):
                            event_type = value_node.value
            if keys:
                key_blob = ";".join(sorted(set(keys)))
                signature = f"{event_type}|{key_blob}"
                signatures.add(signature)
    return signatures


def _collect_widget_tags(paths: list[Path]) -> set[str]:
    pattern = re.compile(r'tag\s*=\s*"([^"]+)"')
    tags: set[str] = set()
    for path in paths:
        if not path.exists():
            continue
        tags.update(pattern.findall(_read(path)))
    return tags


def _decode_emit_signature(signature: str) -> tuple[str, set[str]]:
    event_type, _, key_blob = signature.partition("|")
    keys = {item for item in key_blob.split(";") if item}
    return event_type, keys


def _render_markdown(summary: SnapshotSummary, *, before_root: Path, after_root: Path) -> str:
    return "\n".join(
        [
            "# BTCA Contract Snapshot (Before vs After)",
            "",
            f"- before_root: `{before_root}`",
            f"- after_root: `{after_root}`",
            "- baseline commit: `dd48252`",
            "",
            "## Method Compatibility",
            "",
            f"- before_method_count: `{summary.before_method_count}`",
            f"- after_method_count: `{summary.after_method_count}`",
            f"- missing_methods_in_after: `{len(summary.missing_methods_in_after)}`",
            "",
            "## Field Compatibility (__init__ self assignments)",
            "",
            f"- before_field_count: `{summary.before_field_count}`",
            f"- after_field_count: `{summary.after_field_count}`",
            f"- missing_fields_in_after: `{len(summary.missing_fields_in_after)}`",
            "",
            "## Runtime Payload Signature Snapshot",
            "",
            f"- before_emit_signature_count: `{summary.before_emit_signature_count}`",
            f"- after_emit_signature_count: `{summary.after_emit_signature_count}`",
            f"- missing_emit_signatures_in_after: `{len(summary.missing_emit_signatures_in_after)}`",
            "",
            "## Widget Tag Snapshot",
            "",
            f"- before_widget_tag_count: `{summary.before_widget_tag_count}`",
            f"- after_widget_tag_count: `{summary.after_widget_tag_count}`",
            f"- missing_widget_tags_in_after: `{len(summary.missing_widget_tags_in_after)}`",
            "",
            "## Missing Details",
            "",
            "### Missing Methods",
            "",
            "```text",
            "\n".join(summary.missing_methods_in_after) or "<none>",
            "```",
            "",
            "### Missing Fields",
            "",
            "```text",
            "\n".join(summary.missing_fields_in_after) or "<none>",
            "```",
            "",
            "### Missing Emit Signatures",
            "",
            "```text",
            "\n".join(summary.missing_emit_signatures_in_after) or "<none>",
            "```",
            "",
            "### Missing Widget Tags",
            "",
            "```text",
            "\n".join(summary.missing_widget_tags_in_after) or "<none>",
            "```",
            "",
        ]
    )


def _method_snapshot(before_root: Path, after_root: Path) -> tuple[set[str], set[str]]:
    before_tree = _parse(before_root / "src/gui/panels/btc_auto.py")
    before_class = _find_class(before_tree, "BTCAutoPanel")
    before_methods = _collect_methods(before_class)

    after_methods: set[str] = set()
    after_files = [
        (after_root / "src/gui/panels/btc_auto.py", "BTCAutoPanel"),
        (after_root / "src/gui/panels/btc_auto_parts/btc_auto_runtime_mixin.py", "BTCAutoRuntimeMixin"),
        (after_root / "src/gui/panels/btc_auto_parts/btc_auto_ui_mixin.py", "BTCAutoUIMixin"),
        (after_root / "src/gui/panels/btc_auto_parts/btc_auto_tp_mixin.py", "BTCAutoTPMixin"),
        (after_root / "src/gui/panels/btc_auto_parts/btc_auto_ml_mixin.py", "BTCAutoMLMixin"),
    ]
    for path, class_name in after_files:
        if not path.exists():
            continue
        tree = _parse(path)
        cls = _find_class(tree, class_name)
        after_methods.update(_collect_methods(cls))

    return before_methods, after_methods


def _field_snapshot(before_root: Path, after_root: Path) -> tuple[set[str], set[str]]:
    before_tree = _parse(before_root / "src/gui/panels/btc_auto.py")
    before_class = _find_class(before_tree, "BTCAutoPanel")
    before_fields = _collect_self_fields_from_init(before_class)

    after_tree = _parse(after_root / "src/gui/panels/btc_auto.py")
    after_class = _find_class(after_tree, "BTCAutoPanel")
    after_fields = _collect_self_fields_from_init(after_class)
    return before_fields, after_fields


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--before-root", type=Path, required=True)
    parser.add_argument("--after-root", type=Path, required=True)
    parser.add_argument("--json-out", type=Path, required=True)
    parser.add_argument("--md-out", type=Path, required=True)
    args = parser.parse_args()

    before_root = args.before_root.resolve()
    after_root = args.after_root.resolve()

    before_methods, after_methods = _method_snapshot(before_root, after_root)
    before_fields, after_fields = _field_snapshot(before_root, after_root)

    before_emit = _collect_emit_signatures([before_root / "src/gui/panels/btc_auto.py"])
    after_emit = _collect_emit_signatures(
        [
            after_root / "src/gui/panels/btc_auto.py",
            after_root / "src/gui/panels/btc_auto_parts/btc_auto_runtime_mixin.py",
        ]
    )

    decoded_after = [_decode_emit_signature(sig) for sig in after_emit]
    missing_emit_signatures_in_after: list[str] = []
    for signature in sorted(before_emit):
        before_type, before_keys = _decode_emit_signature(signature)
        compatible = any(
            (after_type == before_type and before_keys.issubset(after_keys))
            for after_type, after_keys in decoded_after
        )
        if not compatible:
            missing_emit_signatures_in_after.append(signature)

    before_tags = _collect_widget_tags([before_root / "src/gui/panels/btc_auto.py"])
    after_tags = _collect_widget_tags(
        [
            after_root / "src/gui/panels/btc_auto.py",
            after_root / "src/gui/panels/btc_auto_parts/btc_auto_ui_mixin.py",
            after_root / "src/gui/panels/btc_auto_parts/btc_auto_ml_mixin.py",
            after_root / "src/gui/panels/btc_auto_parts/btc_auto_tp_mixin.py",
        ]
    )

    summary = SnapshotSummary(
        before_method_count=len(before_methods),
        after_method_count=len(after_methods),
        missing_methods_in_after=sorted(before_methods - after_methods),
        before_field_count=len(before_fields),
        after_field_count=len(after_fields),
        missing_fields_in_after=sorted(before_fields - after_fields),
        before_emit_signature_count=len(before_emit),
        after_emit_signature_count=len(after_emit),
        missing_emit_signatures_in_after=missing_emit_signatures_in_after,
        before_widget_tag_count=len(before_tags),
        after_widget_tag_count=len(after_tags),
        missing_widget_tags_in_after=sorted(before_tags - after_tags),
    )

    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.md_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(asdict(summary), indent=2), encoding="utf-8")
    args.md_out.write_text(_render_markdown(summary, before_root=before_root, after_root=after_root), encoding="utf-8")

    print(json.dumps(asdict(summary), indent=2))
    print(f"json_report={args.json_out}")
    print(f"md_report={args.md_out}")


if __name__ == "__main__":
    main()
