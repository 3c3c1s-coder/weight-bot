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
LEAVE_CHANNEL_NAME = "脱退ログ"
FONT_PATH = "cute_font.ttf"
HISTORY_LIMIT = 500
CHECK_EMOJI = "✅"

JST = datetime.timezone(datetime.timedelta(hours=9))
LOOP_INTERVAL_MINUTES = 1

COLOR_PALETTE = [
    "#FF8FAB",  # ピンク
    "#5FA8D3",  # スカイブルー
    "#70C1B3",  # ミントグリーン
    "#F4A261",  # アプリコット
    "#9B72CF",  # ラベンダー
    "#E76F51",  # コーラル
    "#4EA8DE",  # ブルー
    "#90BE6D",  # ライム
]

intents = discord.Intents.default()
intents.message_content = True
intents.reactions = True
intents.members = True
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


def parse_delta(text: str):
    """前日比の入力（例: -0.1, +0.2, 0, -1.5, －0.3）を float で返す"""
    normalized = text.translate(
        str.maketrans("＋－−ー０１２３４５６７８９．", "+---0123456789.")
    )
    m = re.search(r"([+-]?\d+(?:\.\d{1,2})?)", normalized)
    if not m:
        return None
    val = float(m.group(1))
    if -20.0 <= val <= 20.0:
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


def get_author_info(message: discord.Message):
    user_id = message.author.id
    if hasattr(message.author, "display_name") and message.author.display_name:
        label = message.author.display_name
    else:
        label = message.author.name
    return user_id, label


async def collect_deltas_from_history(channel: discord.TextChannel, mark_unchecked: bool = True):
    """過去ログ（最大500件）から (日時JST, 前日比, user_id, 表示名) を集める"""
    records = []
    recent_messages = [msg async for msg in channel.history(limit=HISTORY_LIMIT)]
    recent_messages.reverse()

    for msg in recent_messages:
        if msg.author.bot:
            continue
        delta = parse_delta(msg.content)
        if delta is not None:
            if mark_unchecked:
                await ensure_check(msg)
            dt_jst = msg.created_at.astimezone(JST)
            user_id, label = get_author_info(msg)
            records.append((dt_jst, delta, user_id, label))
    return records


def format_signed(val: float) -> str:
    if abs(val) < 0.05:
        return "0.0"
    return f"{val:+.1f}"


def create_weight_graph(records):
    """全員0スタート・入力された前日比を累積加算して色分け＆凡例付きグラフを生成"""
    if not records:
        return None

    font_prop = fm.FontProperties(fname=FONT_PATH) if os.path.exists(FONT_PATH) else None

    ordered_users = []
    user_labels = {}
    for _, _, uid, label in records:
        if uid not in user_labels:
            ordered_users.append(uid)
        user_labels[uid] = label

    user_colors = {
        uid: COLOR_PALETTE[idx % len(COLOR_PALETTE)]
        for idx, uid in enumerate(ordered_users)
    }

    per_user_day = {}
    all_days = set()
    for dt_jst, delta, uid, _ in records:
        day = dt_jst.replace(hour=0, minute=0, second=0, microsecond=0)
        all_days.add(day)
        per_user_day[(uid, day)] = delta

    sorted_days = sorted(all_days)
    date_labels = [d.strftime("%m/%d") for d in sorted_days]
    day_to_x = {d: i for i, d in enumerate(sorted_days)}

    fig, ax = plt.subplots(figsize=(9.5, 5.2), dpi=150)
    fig.patch.set_facecolor("#FFF9FB")
    ax.set_facecolor("#FFFFFF")

    ax.axhline(0.0, color="#8D99AE", linestyle="--", linewidth=1.4, alpha=0.85, zorder=1)

    all_totals = [0.0]

    for uid in ordered_users:
        user_day_deltas = [
            (d, per_user_day[(uid, d)])
            for d in sorted_days
            if (uid, d) in per_user_day
        ]
        if not user_day_deltas:
            continue

        xs = []
        ys = []
        cumulative = 0.0
        for d, delta in user_day_deltas:
            cumulative += delta
            xs.append(day_to_x[d])
            ys.append(cumulative)

        all_totals.extend(ys)
        color = user_colors[uid]
        label = user_labels[uid]

        ax.plot(
            xs,
            ys,
            label=f"{label}（累計: {format_signed(ys[-1])}kg）",
            color=color,
            linewidth=2.5,
            marker="o",
            markersize=7,
            markerfacecolor=color,
            markeredgecolor="#FFFFFF",
            markeredgewidth=1.2,
            zorder=3,
        )

        for x_val, y_val in zip(xs, ys):
            ax.annotate(
                format_signed(y_val),
                (x_val, y_val),
                textcoords="offset points",
                xytext=(0, 8),
                ha="center",
                fontsize=8.5,
                color="#594A4E",
                fontproperties=font_prop,
            )

    ax.set_xticks(range(len(date_labels)))
    ax.set_xticklabels(
        date_labels,
        rotation=30,
        ha="right",
        fontsize=9,
        color="#594A4E",
        fontproperties=font_prop,
    )
    ax.set_ylabel("開始時からの増減 (kg)", color="#594A4E", fontproperties=font_prop)
    ax.tick_params(axis="y", colors="#594A4E")

    y_min, y_max = min(all_totals), max(all_totals)
    margin = max((y_max - y_min) * 0.25, 0.8)
    ax.set_ylim(y_min - margin, y_max + margin)

    ax.grid(True, linestyle="--", alpha=0.5, color="#FFC2D1")
    for spine in ax.spines.values():
        spine.set_edgecolor("#FFC2D1")

    ax.set_title(
        "みんなの体重推移（0スタート・前日比累積）",
        fontsize=14,
        color="#FB6F92",
        pad=14,
        fontproperties=font_prop,
    )

    leg = ax.legend(
        loc="upper left",
        frameon=True,
        facecolor="#FFF9FB",
        edgecolor="#FFC2D1",
        prop=font_prop,
    )
    for text in leg.get_texts():
        text.set_color("#594A4E")

    plt.tight_layout()
    buf = io.BytesIO()
    plt.savefig(buf, format="png")
    plt.close(fig)
    buf.seek(0)
    return buf


async def already_posted_today(channel: discord.TextChannel, today_jst: datetime.date) -> bool:
    """再起動後でも、今日すでにBotがグラフ画像を投稿済みなら True を返す"""
    async for msg in channel.history(limit=20):
        if bot.user and msg.author.id != bot.user.id:
            continue
        if msg.created_at.astimezone(JST).date() != today_jst:
            break
        if msg.attachments:
            return True
    return False


async def post_graph_for_guild(guild: discord.Guild, mark_unchecked: bool = True):
    weight_ch = discord.utils.get(guild.text_channels, name=WEIGHT_CHANNEL_NAME)
    graph_ch = discord.utils.get(guild.text_channels, name=GRAPH_CHANNEL_NAME) or weight_ch
    if not weight_ch or not graph_ch:
        return False

    records = await collect_deltas_from_history(weight_ch, mark_unchecked=mark_unchecked)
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

    # 再起動時はグラフ投稿せず、未チェックの体重投稿への ✅ 同期のみ行う
    if not startup_sync_done:
        startup_sync_done = True
        for guild in bot.guilds:
            weight_ch = discord.utils.get(guild.text_channels, name=WEIGHT_CHANNEL_NAME)
            if weight_ch:
                await collect_deltas_from_history(weight_ch, mark_unchecked=True)

    if not daily_graph_check.is_running():
        daily_graph_check.start()


@tasks.loop(minutes=LOOP_INTERVAL_MINUTES)
async def daily_graph_check():
    global last_daily_graph_date
    now_jst = datetime.datetime.now(JST)

    # 毎朝 5:00〜5:09 の時間帯のみ自動投稿対象
    if not (now_jst.hour == 5 and now_jst.minute < 10):
        return

    today = now_jst.date()
    if last_daily_graph_date == today:
        return

    posted_any = False
    for guild in bot.guilds:
        graph_ch = discord.utils.get(guild.text_channels, name=GRAPH_CHANNEL_NAME)
        if graph_ch and await already_posted_today(graph_ch, today):
            posted_any = True
            continue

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
        delta = parse_delta(message.content)
        if delta is not None:
            await ensure_check(message)

    await bot.process_commands(message)


@bot.event
async def on_member_remove(member: discord.Member):
    """メンバー脱退時に #脱退ログ へ通知（監査ログでキック/BANも判別）"""
    guild = member.guild
    ch = discord.utils.get(guild.text_channels, name=LEAVE_CHANNEL_NAME)
    if not ch:
        return

    now_jst = datetime.datetime.now(JST).strftime("%Y-%m-%d %H:%M")
    reason_text = "自主脱退（または不明）"

    try:
        async for entry in guild.audit_logs(limit=5):
            if entry.target and entry.target.id == member.id:
                if entry.action == discord.AuditLogAction.kick:
                    actor = entry.user.display_name if entry.user else "不明"
                    reason_text = f"キック（実行者: {actor}）"
                    break
                if entry.action == discord.AuditLogAction.ban:
                    actor = entry.user.display_name if entry.user else "不明"
                    reason_text = f"BAN（実行者: {actor}）"
                    break
    except discord.Forbidden:
        reason_text = "判別不可（監査ログ権限なし）"

    await ch.send(
        f"👋 **{member.display_name}**（`{member.name}` / ID: `{member.id}`）が抜けたよ — {reason_text}（{now_jst} JST）"
    )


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
