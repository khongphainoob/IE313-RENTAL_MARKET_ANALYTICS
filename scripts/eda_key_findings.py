"""EDA - các phát hiện chính (phục vụ báo cáo + ôn thi).

Chạy từ thư mục gốc dự án:
    python scripts/eda_key_findings.py

Đầu ra:
    reports/figures/fig_a1_missing_rate.png       - tỉ lệ khuyết các trường chính (dữ liệu thô)
    reports/figures/fig_a2_cleaning_funnel.png    - phễu làm sạch 7.046 -> 6.324
    reports/figures/fig_b1_distance_decay.png     - đơn giá giảm theo khoảng cách tới Q.1 + theo quận
    reports/figures/fig_b2_amenity_confounding.png- phần bù tiện ích: so sánh thô vs. trong cùng quận
    reports/figures/fig_b3_data_traps.png         - tiền cọc = 1 tháng (rò rỉ) + tin KTX/ở ghép
    reports/eda_key_numbers.json                  - toàn bộ con số dùng trong báo cáo/slide
"""

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

BASE = Path(__file__).resolve().parents[1]
sys.path.append(str(BASE))

RAW = BASE / "data" / "interim" / "deduplicated_data.parquet"
CLEAN = BASE / "data" / "processed" / "rental_cleaned_full.csv"
AUDIT = BASE / "data" / "processed" / "data_audit_report.json"
FIG = BASE / "reports" / "figures"
OUT_JSON = BASE / "reports" / "eda_key_numbers.json"

BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#9a9a9a"
plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "figure.dpi": 110,
    "savefig.dpi": 300,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "grid.alpha": 0.25,
})


def save(fig, name):
    FIG.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(FIG / name, bbox_inches="tight")
    plt.close(fig)
    print("  saved", FIG / name)


def main(raw_path: Path = RAW):
    raw = pd.read_parquet(raw_path)
    df = pd.read_csv(CLEAN, low_memory=False)
    rooms = df[df["is_shared_or_dorm"] == 0]
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    K = {"n_raw": len(raw), "n_clean": len(df), "n_rooms": len(rooms)}

    # ---------------- (a) Nhiễu & khuyết ----------------
    cols = {"deposit": "Tiền cọc", "furnishing_rent": "Nội thất", "is_main_street": "Mặt tiền/hẻm",
            "size": "Diện tích", "street_name": "Tên đường", "price": "Giá"}
    miss = (raw[list(cols)].isna().mean() * 100).rename(index=cols).sort_values()
    K["missing_pct"] = miss.round(1).to_dict()
    size_na = raw.groupby("region_name")["size"].apply(lambda s: s.isna().mean() * 100)
    K["size_missing_by_region_pct"] = size_na.round(1).to_dict()
    p = raw["price"] / 1e6
    K["raw_price_max_million"] = float(p.max())
    K["raw_size_max_m2"] = float(raw["size"].max())

    fig, ax = plt.subplots(figsize=(8, 4))
    ax.barh(miss.index, miss.values, color=[ORANGE if v > 20 else BLUE for v in miss.values])
    for i, v in enumerate(miss.values):
        ax.text(v + 0.5, i, f"{v:.1f}%", va="center", fontsize=9)
    ax.set_xlabel("% tin bị khuyết (dữ liệu thô)")
    ax.set_title(f"Tỉ lệ khuyết các trường chính - {len(raw):,} tin thô", fontweight="bold")
    save(fig, "fig_a1_missing_rate.png")

    steps = pd.DataFrame(audit["funnel_steps"])
    steps = steps[steps["step"] != "1a_DedupAdId"]
    labels = ["Thô", "Khử trùng\nmôi giới", "Miền hợp lệ\ngiá/diện tích", "Grouped IQR\ntheo quận", "Điền khuyết"]
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(labels, steps["count"], color=BLUE)
    for i, (c, d) in enumerate(zip(steps["count"], steps["dropped"])):
        ax.text(i, c + 60, f"{c:,}" + (f"\n(-{d})" if d else ""), ha="center", fontsize=9)
    ax.set_ylim(0, steps["count"].max() * 1.15)
    ax.set_ylabel("Số tin còn lại")
    ax.set_title("Phễu làm sạch dữ liệu (giữ lại 89,75%)", fontweight="bold")
    save(fig, "fig_a2_cleaning_funnel.png")

    # ---------------- (b1) Vị trí quyết định đơn giá ----------------
    bins = [0, 3, 6, 10, 15, 25, 80]
    names = ["0-3", "3-6", "6-10", "10-15", "15-25", ">25"]
    df["dist_bin"] = pd.cut(df["dist_to_q1_km"], bins, labels=names)
    dist_tbl = df.groupby("dist_bin", observed=True).agg(
        n=("price_million", "size"),
        med_ppm2=("price_per_m2_k", "median"),
        med_price=("price_million", "median"))
    rho, _ = stats.spearmanr(df["dist_to_q1_km"], df["price_per_m2_k"])
    groups = [g.values for _, g in df.groupby("area_group")["price_per_m2_k"] if len(g) >= 10]
    h, pv = stats.kruskal(*groups)
    k = len(groups)
    eta2 = (h - k + 1) / (sum(map(len, groups)) - k)
    area_tbl = (df.groupby("area_group").agg(n=("price_million", "size"),
                                             med_ppm2=("price_per_m2_k", "median"),
                                             med_price=("price_million", "median"))
                .query("n >= 30").sort_values("med_ppm2"))
    K["distance"] = {"spearman_rho_ppm2": round(rho, 3),
                     "by_bin": dist_tbl.round(1).reset_index().to_dict("records")}
    K["district"] = {"kruskal_H": round(h, 1), "p_value": float(pv), "eta2": round(eta2, 3),
                     "by_area": area_tbl.round(1).reset_index().to_dict("records")}
    rho_size_price, _ = stats.spearmanr(df["size_m2"], df["price_million"])
    rho_size_ppm2, _ = stats.spearmanr(df["size_m2"], df["price_per_m2_k"])
    K["size"] = {"rho_price": round(rho_size_price, 3), "rho_ppm2": round(rho_size_ppm2, 3)}

    fig, axes = plt.subplots(1, 2, figsize=(13, 5), gridspec_kw={"width_ratios": [1, 1.3]})
    ax = axes[0]
    ax.plot(names, dist_tbl["med_ppm2"], marker="o", color=BLUE, lw=2)
    for i, (v, n) in enumerate(zip(dist_tbl["med_ppm2"], dist_tbl["n"])):
        ax.annotate(f"{v:.0f}k\n(n={n})", (i, v), textcoords="offset points", xytext=(0, 8),
                    ha="center", fontsize=8)
    ax.set_ylim(0, dist_tbl["med_ppm2"].max() * 1.25)
    ax.set_xlabel("Khoảng cách tới Chợ Bến Thành (km)")
    ax.set_ylabel("Đơn giá trung vị (nghìn đ/m²)")
    ax.set_title(f"Đơn giá giảm theo khoảng cách (Spearman ρ = {rho:.2f})", fontweight="bold")
    ax = axes[1]
    ax.barh(area_tbl.index, area_tbl["med_ppm2"],
            color=[ORANGE if i in (0, len(area_tbl) - 1) else BLUE for i in range(len(area_tbl))])
    ax.set_xlabel("Đơn giá trung vị (nghìn đ/m²)")
    ax.tick_params(axis="y", labelsize=8)
    ax.set_title(f"Theo quận/huyện (Kruskal-Wallis H={h:.0f}, η²={eta2:.2f})", fontweight="bold")
    save(fig, "fig_b1_distance_decay.png")

    # ---------------- (b2) Tiện ích: so sánh thô bị nhiễu ----------------
    amen = {"has_ac": "Máy lạnh", "has_mezzanine": "Gác lửng",
            "is_free_curfew": "Giờ tự do", "has_balcony_window": "Ban công/cửa sổ"}
    rows = []
    for c, lab in amen.items():
        g0 = rooms.loc[rooms[c] == 0, "price_per_m2_k"]
        g1 = rooms.loc[rooms[c] == 1, "price_per_m2_k"]
        _, pval = stats.mannwhitneyu(g1, g0)
        raw_prem = (g1.median() / g0.median() - 1) * 100
        within = rooms.groupby(["area_group", c])["price_per_m2_k"].median().unstack().dropna()
        within_prem = ((within[1] / within[0] - 1) * 100).median()
        rows.append({"amenity": lab, "share_pct": round(g1.size / len(rooms) * 100, 1),
                     "raw_premium_pct": round(raw_prem, 1),
                     "within_district_premium_pct": round(within_prem, 1), "p_value": float(pval)})
    amen_df = pd.DataFrame(rows)
    mez = rooms.groupby("has_mezzanine")["dist_to_q1_km"].median()
    K["amenities"] = rows
    K["mezzanine_median_dist_km"] = {"khong_gac": round(mez[0], 2), "co_gac": round(mez[1], 2)}
    K["mezzanine_eq_tier2"] = bool(
        (pd.crosstab(rooms["market_cluster"], rooms["has_mezzanine"], normalize="index")
         .loc["Tier 2: Tiện nghi tầm trung", 1]) > 0.99)

    fig, ax = plt.subplots(figsize=(8, 4.2))
    y = np.arange(len(amen_df))
    ax.barh(y + 0.2, amen_df["raw_premium_pct"], 0.38, color=GRAY, label="So sánh thô (toàn bộ)")
    ax.barh(y - 0.2, amen_df["within_district_premium_pct"], 0.38, color=BLUE,
            label="Trong cùng quận (trung vị)")
    ax.axvline(0, color="black", lw=0.8)
    ax.set_yticks(y, amen_df["amenity"])
    ax.set_xlabel("Chênh lệch đơn giá trung vị (%) có vs. không có tiện ích")
    ax.set_title("Phần bù tiện ích: so sánh thô bị nhiễu bởi vị trí", fontweight="bold")
    ax.legend(loc="lower right", fontsize=8)
    save(fig, "fig_b2_amenity_confounding.png")

    # ---------------- (b3) Bẫy dữ liệu: tiền cọc & KTX ----------------
    ratio = (df["deposit_million"] / df["price_million"]).round(2)
    K["deposit_eq_1month_pct"] = round((ratio == 1).mean() * 100, 1)
    dorm = df[df["is_shared_or_dorm"] == 1]
    K["dorm"] = {"n": len(dorm), "pct": round(len(dorm) / len(df) * 100, 1),
                 "median_price": float(dorm["price_million"].median()),
                 "room_median_price": float(rooms["price_million"].median())}
    sel = df.groupby("seller_type").agg(n=("price_million", "size"), med_price=("price_million", "median"))
    K["seller"] = sel.reset_index().to_dict("records")
    model = json.loads((BASE / "data" / "processed" / "model_report.json").read_text(encoding="utf-8"))
    K["model_report_keys"] = list(model)[:20]

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2))
    ax = axes[0]
    bucket = pd.cut(ratio, [-0.01, 0.5, 0.99, 1.01, 1.99, 2.01, 100],
                    labels=["≤0,5", "0,5-1", "= 1", "1-2", "= 2", ">2"]).value_counts(sort=False)
    ax.bar(bucket.index.astype(str), bucket.values / len(df) * 100,
           color=[ORANGE if s == "= 1" else BLUE for s in bucket.index.astype(str)])
    ax.set_xlabel("Tiền cọc / tiền thuê 1 tháng")
    ax.set_ylabel("% tin")
    ax.set_title(f"{K['deposit_eq_1month_pct']}% tin cọc đúng 1 tháng → rò rỉ mục tiêu", fontweight="bold")
    ax = axes[1]
    ax.hist(rooms["price_million"], bins=np.arange(0, 14, 0.5), color=BLUE, alpha=0.8,
            density=True, label=f"Phòng (n={len(rooms):,})")
    ax.hist(dorm["price_million"], bins=np.arange(0, 14, 0.5), color=ORANGE, alpha=0.75,
            density=True, label=f"KTX/ở ghép (n={len(dorm)})")
    ax.set_xlabel("Giá thuê (triệu/tháng)")
    ax.set_ylabel("Mật độ")
    ax.set_title("Tin KTX/ở ghép: giá theo giường, không phải 'tin rẻ'", fontweight="bold")
    ax.legend(fontsize=8)
    save(fig, "fig_b3_data_traps.png")

    OUT_JSON.write_text(json.dumps(K, ensure_ascii=False, indent=2, default=float), encoding="utf-8")
    print("  saved", OUT_JSON)
    return K


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else RAW)
