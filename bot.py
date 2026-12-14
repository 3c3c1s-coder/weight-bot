from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import threading
import discord
from discord.ext import commands
from matplotlib import font_manager, rcParams
import matplotlib.pyplot as plt

TOKEN = os.environ["DISCORD_TOKEN"]
TARGET_CHANNEL_NAME = "体重記録"
DATA_FILE = "weights.json"
FONT_FILE = "cute_font.ttf"

# 可愛いパステルカラーパレット
PASTEL_COLORS = [
    "#FF8FAB",  # パステルピンク
    "#6BCB77",  # パステルミント
    "#A685E2",  # パステルラベンダー
    "#6EC6FF",  # パステルスカイブルー
    "#FFB36B",  # パステルピーチ
    "#F48FB1",  # ローズピンク
    "#4DD0E1",  # アクア
]
PASTEL_BG = "#FFF9FB"  # ほんのりピンクがかったクリーム背景
PASTEL_GRID = "#F3DCE5"  # 優しいピンクグレーのグリッド
PASTEL_TEXT = "#5C4B51"  # 柔らかなチャコールブラウンの文字色

intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)


class HealthCheckHandler(BaseHTTPRequestHandler):

  def do_GET(self):
    self.send_response(200)
    self.send_header("Content-Type", "text/plain; charset=utf-8")
    self.end_headers()
    self.wfile.write(b"OK")

  def log_message(self, format, *args):
    return


def start_keepalive_server():
  port = int(os.environ.get("PORT", "10000"))
  server = ThreadingHTTPServer(("0.0.0.0", port), HealthCheckHandler)
  thread = threading.Thread(target=server.serve_forever, daemon=True)
  thread.start()


def normalize_date_str(date_str: str, default_year: int | None = None) -> str:
  """日付文字列を YYYY-MM-DD 形式に正規化する。"""
  s = str(date_str).strip()
  # すでに YYYY-MM-DD 形式ならそのまま返す
  if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
    return s

  # 旧形式 MM/DD への後方互換対応
  m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", s)
  if m:
    month = int(m.group(1))
    day = int(m.group(2))
    year = default_year if default_year is not None else datetime.now().year
    return f"{year:04d}-{month:02d}-{day:02d}"

  return s


def load_data():
  if not os.path.exists(DATA_FILE):
    return {}

  with open(DATA_FILE, "r", encoding="utf-8") as f:
    raw_data = json.load(f)

  if not isinstance(raw_data, dict):
    return {}

  current_year = datetime.now().year
  normalized = {}
  changed = False

  for user_id, entries in raw_data.items():
    if not isinstance(entries, list):
      continue
    new_entries = []
    for item in entries:
      if not isinstance(item, dict) or "date" not in item or "weight" not in item:
        continue
      orig_date = str(item["date"])
      norm_date = normalize_date_str(orig_date, default_year=current_year)
      if norm_date != orig_date:
        changed = True
      new_item = dict(item)
      new_item["date"] = norm_date
      new_entries.append(new_item)
    normalized[str(user_id)] = new_entries

  if changed:
    save_data(normalized)

  return normalized


def save_data(data):
  with open(DATA_FILE, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)


def extract_weight(text: str):
  cleaned = text.strip()
  match = re.fullmatch(r"(\d{2,3}(?:\.\d{1,2})?)\s*(?:kg|KG|キロ)?", cleaned)
  if not match:
    return None
  val = float(match.group(1))
  if 20.0 <= val <= 250.0:
    return val
  return None


def apply_cute_font():
  base_dir = os.path.dirname(os.path.abspath(__file__))
  font_path = os.path.join(base_dir, FONT_FILE)
  if os.path.exists(font_path):
    font_manager.fontManager.addfont(font_path)
    prop = font_manager.FontProperties(fname=font_path)
    rcParams["font.family"] = prop.get_name()
  else:
    for name in ["Meiryo", "MS Gothic", "Yu Gothic"]:
      if any(
          name.lower() in f.name.lower()
          for f in font_manager.fontManager.ttflist
      ):
        rcParams["font.sans-serif"] = [name]
        break
  rcParams["axes.unicode_minus"] = False


def make_graph_image(data: dict, out_path: str = "weight_graph.png"):
  apply_cute_font()

  fig, ax = plt.subplots(figsize=(10, 5), facecolor=PASTEL_BG)
  ax.set_facecolor("#FFFFFF")

  has_any = False
  color_idx = 0

  for user_id, entries in data.items():
    if not entries:
      continue
    sorted_entries = sorted(entries, key=lambda x: x["date"])
    x_labels = [e["date"] for e in sorted_entries]
    y_vals = [e["weight"] for e in sorted_entries]
    label_name = sorted_entries[-1].get("name", f"User_{user_id}")

    line_color = PASTEL_COLORS[color_idx % len(PASTEL_COLORS)]
    color_idx += 1

    ax.plot(
        x_labels,
        y_vals,
        marker="o",
        markersize=8,
        markerfacecolor=line_color,
        markeredgecolor="#FFFFFF",
        markeredgewidth=2,
        linewidth=3,
        color=line_color,
        label=label_name,
    )
    has_any = True

  if not has_any:
    plt.close(fig)
    return False

  ax.set_title(
      "みんなの体重推移グラフ",
      fontsize=16,
      fontweight="bold",
      color=PASTEL_TEXT,
      pad=14,
  )
  ax.set_xlabel("日付（年-月-日）", fontsize=12, color=PASTEL_TEXT, labelpad=8)
  ax.set_ylabel("体重 (kg)", fontsize=12, color=PASTEL_TEXT, labelpad=8)
  ax.tick_params(axis="x", rotation=35, colors=PASTEL_TEXT)
  ax.tick_params(axis="y", colors=PASTEL_TEXT)

  for spine_name in ["top", "right"]:
    ax.spines[spine_name].set_visible(False)
  for spine_name in ["bottom", "left"]:
    ax.spines[spine_name].set_color("#E6C7D2")
    ax.spines[spine_name].set_linewidth(1.5)

  ax.grid(True, linestyle="--", linewidth=1, color=PASTEL_GRID, alpha=0.9)

  legend = ax.legend(
      facecolor="#FFF9FB",
      edgecolor="#F3DCE5",
      framealpha=0.95,
  )
  for text in legend.get_texts():
    text.set_color(PASTEL_TEXT)

  plt.tight_layout()
  plt.savefig(out_path, dpi=150, facecolor=fig.get_facecolor())
  plt.close(fig)
  return True


@bot.event
async def on_ready():
  print(f"ログイン完了！: {bot.user}")


@bot.event
async def on_message(message: discord.Message):
  if message.author.bot:
    return

  if getattr(message.channel, "name", None) == TARGET_CHANNEL_NAME:
    weight = extract_weight(message.content)
    if weight is not None:
      data = load_data()
      uid = str(message.author.id)
      today_str = datetime.now().strftime("%Y-%m-%d")
      display_name = message.author.display_name

      data.setdefault(uid, [])
      updated = False
      for item in data[uid]:
        if item["date"] == today_str:
          item["weight"] = weight
          item["name"] = display_name
          updated = True
          break

      if not updated:
        data[uid].append({
            "date": today_str,
            "weight": weight,
            "name": display_name,
        })

      save_data(data)
      action_word = "更新" if updated else "記録"
      await message.add_reaction("✅")
      await message.reply(
          f"**{display_name}** さんの体重を **{weight:.1f}kg**"
          f" で{action_word}したよ〜！"
      )
      return

  await bot.process_commands(message)


@bot.command(name="graph")
async def graph_cmd(ctx: commands.Context):
  data = load_data()
  if not data:
    await ctx.send(
        "まだ体重データが1件もないよ！`#体重記録` に `65.2` みたいに数字を入れてみてね✨"
    )
    return

  img_path = "weight_graph.png"
  ok = make_graph_image(data, img_path)
  if not ok:
    await ctx.send("グラフにできるデータがまだないみたい！")
    return

  await ctx.send(
      "みんな最新の体重推移グラフだよ〜！📊🔥", file=discord.File(img_path)
  )


start_keepalive_server()
bot.run(TOKEN)
