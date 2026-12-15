import os
import re
import io
import datetime
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
import discord
from discord.ext import commands, tasks
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm

TOKEN = os.environ.get("DISCORD_TOKEN")
WEIGHT_CHANNEL_NAME = "体重記録"
GRAPH_CHANNEL_NAME = "グラフ"
FONT_PATH = "cute_font.ttf"
HISTORY_LIMIT = 500
CHECK_EMOJI = "✅"

JST = datetime.timezone(datetime.timedelta(hours=9))
LOOP_INTERVAL_MINUTES = 5

intents = discord.Intents.default()
intents.message_content = True
intents.reactions = True
bot = commands.Bot(command_prefix="!", intents=intents)

last_daily_graph_date = None
startup_sync_done = False


class HealthCheckHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, format, *args):
        return


def start_keepalive_server():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthCheckHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()


def parse_weight(text: str):
    m = re.search(r"(\d{2,3}(?:\.\d{1,2})?)", text)
    if not m:
        return None
    val = float(m.group(1))
    if 30.0 <= val <= 250.0:
        return val
    return None


def message_has_check(message: discord.Message) -> bool:
    return any(str(r.emoji) == CHECK_EMOJI for r in message.reactions)


async def ensure_check(message: discord.Message):
    if not message_has_check(message):
        try:
            await message.add_reaction(CHECK_EMOJI)
        except Exception as e:
            print(f"リアクション付与エラー: {e}")


async def collect_weights_from_history(channel: discord.TextChannel, mark_unchecked: bool = True):
    records = []
    recent_messages = [msg async for msg in channel.history(limit=HISTORY_LIMIT)]
    recent_messages.reverse()

    for msg in recent_messages:
        if msg.author.bot:
            continue
        w = parse_weight(msg.content)
        if w is not None:
            if mark_unchecked:
                await ensure_check(msg)
            dt_jst = msg.created_at.astimezone(JST)
            records.append((dt_jst, w))
    return records


def create_weight_graph(records):
    if not records:
        return None

    dates = [r[0].strftime("%m/%d") for r in records]
    weights = [r[1] for r in records]

    font_prop = fm.FontProperties(fname=FONT_PATH) if os.path.exists(FONT_PATH) else None

    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=150)
    fig.patch.set_facecolor("#FFF9FB")
    ax.set_facecolor("#FFFFFF")

    x = range(len(weights))
    ax.plot(
        x,
        weights,
        color="#FF8FAB",
        linewidth=2.8,
        marker="o",
        markersize=7,
        markerfacecolor="#FFB3C6",
        markeredgecolor="#FB6F92",
        markeredgewidth=1.5,
    )

    for i, w in enumerate(weights):
        ax.annotate(
            f"{w:.1f}",
            (i, w),
            textcoords="offset points",
            xytext=(0, 8),
            ha="center",
            fontsize=9,
            color="#594A4E",
            fontproperties=font_prop,
        )

    ax.set_xticks(list(x))
    ax.set_xticklabels(dates, rotation=30, ha="right", fontsize=9, color="#594A4E", fontproperties=font_prop)
    ax.tick_params(axis="y", colors="#594A4E")

    y_min, y_max = min(weights), max(weights)
    margin = max((y_max - y_min) * 0.25, 0.8)
    ax.set_ylim(y_min - margin, y_max + margin)

    ax.grid(True, linestyle="--", alpha=0.5, color="#FFC2D1")
    for spine in ax.spines.values():
        spine.set_edgecolor("#FFC2D1")

    title_text = f"体重の推移（最新: {weights[-1]:.1f} kg）"
    ax.set_title(title_text, fontsize=14, color="#FB6F92", pad=12, fontproperties=font_prop)

    plt.tight_layout()
    buf = io.BytesIO()
    plt.savefig(buf, format="png")
    plt.close(fig)
    buf.seek(0)
    return buf


async def post_graph_for_guild(guild: discord.Guild, mark_unchecked: bool = True):
    weight_ch = discord.utils.get(guild.text_channels, name=WEIGHT_CHANNEL_NAME)
    graph_ch = discord.utils.get(guild.text_channels, name=GRAPH_CHANNEL_NAME) or weight_ch
    if not weight_ch or not graph_ch:
        return False

    records = await collect_weights_from_history(weight_ch, mark_unchecked=mark_unchecked)
    if not records:
        return False

    buf = create_weight_graph(records)
    if not buf:
        return False

    file = discord.File(buf, filename="weight_graph.png")
    await graph_ch.send(file=file)
    return True


@bot.event
async def on_ready():
    global startup_sync_done
    print(f"ログイン完了！: {bot.user}")

    if not startup_sync_done:
        startup_sync_done = True
        for guild in bot.guilds:
            weight_ch = discord.utils.get(guild.text_channels, name=WEIGHT_CHANNEL_NAME)
            if weight_ch:
                await collect_weights_from_history(weight_ch, mark_unchecked=True)

    if not daily_graph_check.is_running():
        daily_graph_check.start()


@tasks.loop(minutes=LOOP_INTERVAL_MINUTES)
async def daily_graph_check():
    global last_daily_graph_date
    now_jst = datetime.datetime.now(JST)

    if now_jst.hour < 5:
        return

    today = now_jst.date()
    if last_daily_graph_date == today:
        return

    posted_any = False
    for guild in bot.guilds:
        ok = await post_graph_for_guild(guild, mark_unchecked=True)
        if ok:
            posted_any = True

    if posted_any:
        last_daily_graph_date = today


@daily_graph_check.before_loop
async def before_daily_graph_check():
    await bot.wait_until_ready()


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return

    if message.guild and message.channel.name == WEIGHT_CHANNEL_NAME:
        w = parse_weight(message.content)
        if w is not None:
            await ensure_check(message)

    await bot.process_commands(message)


@bot.command(name="graph")
async def graph_command(ctx: commands.Context):
    if not ctx.guild:
        return
    ok = await post_graph_for_guild(ctx.guild, mark_unchecked=True)
    if not ok:
        await ctx.send("まだ体重の記録が見つからないみたい！")


if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError("環境変数 DISCORD_TOKEN が設定されていません。")
    start_keepalive_server()
    bot.run(TOKEN)
