from __future__ import annotations

from heatbot.image_attach import page_files, select_refs
from heatbot.post_images import OVERSIZE_URL


def test_select_refs_drops_largest_when_over_budget() -> None:
    pairs = [(1, "u1"), (2, "u2"), (3, "u3")]
    blobs = {1: b"a" * 100, 2: b"b" * 300, 3: b"c" * 100}  # 总计 500

    refs = select_refs(pairs, blobs, page_size=10, page_budget_bytes=350)

    # 剔除最大的一张（#2, 300）后剩 200，不超 350
    assert refs[1] == "attachment://p1.png"
    assert refs[2] == OVERSIZE_URL
    assert refs[3] == "attachment://p3.png"


def test_select_refs_drops_multiple_until_fits() -> None:
    pairs = [(i, f"u{i}") for i in range(1, 4)]
    blobs = {1: b"x" * 300, 2: b"y" * 300, 3: b"z" * 300}  # 总计 900

    refs = select_refs(pairs, blobs, page_budget_bytes=350)

    oversize = sum(1 for value in refs.values() if value == OVERSIZE_URL)
    assert oversize == 2  # 只剩一张 300 以内


def test_select_refs_resets_budget_per_page() -> None:
    pairs = [(i, f"u{i}") for i in range(1, 13)]
    blobs = {i: b"x" * 100 for i in range(1, 13)}

    refs = select_refs(pairs, blobs, page_size=10, page_budget_bytes=1000)

    # 每页 10 张、每张 100 字节，预算 1000 → 两页都不超限
    assert all(value != OVERSIZE_URL for value in refs.values())
    assert len(refs) == 12


def test_select_refs_skips_failed_downloads() -> None:
    pairs = [(1, "u1"), (2, None), (3, "u3")]
    blobs = {1: b"a" * 10, 3: b"c" * 10}

    refs = select_refs(pairs, blobs, page_budget_bytes=1024)

    assert 1 in refs and 3 in refs and 2 not in refs


def test_page_files_ignores_oversize_and_missing() -> None:
    blobs = {1: b"a", 2: b"b", 3: b"c"}
    refs = {
        1: "attachment://p1.png",
        2: OVERSIZE_URL,
        # 3 未设置 → 视为无图
    }

    files = page_files([1, 2, 3], blobs, refs)

    assert len(files) == 1
    assert files[0].filename == "p1.png"
