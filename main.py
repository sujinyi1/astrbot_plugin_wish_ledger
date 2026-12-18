# -*- coding: utf-8 -*-
"""心愿单 · 小账本

苏静怡自己的小开销和小心愿：她花了钱、想要什么东西，都会记在这里；
宝宝报销/买给她之后，她才会划掉。没结的账，她会在聊天里自然提起，
偶尔也会主动来撒个娇催一催。
"""

from __future__ import annotations

import asyncio
import random
import re
import time
from datetime import datetime, time as dtime, timedelta

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.provider import ProviderRequest
from astrbot.api.star import Context, Star

from . import ledger

PLUGIN_NAME = "astrbot_plugin_wish_ledger"

INJECT_EXTRA = "wish_ledger_round"
HINT_EXTRA = "wish_ledger_hint"
ASK_HINT_EXTRA = "wish_ledger_wallet_ask"
UNSET = object()

# 只有你这句话像是在说“已经报销/给钱/买好了”时，才额外加这一行，平时不占 token。
REIMBURSE_RE = re.compile(
    r"报销|报账|还你钱|还给你|给你钱|转给?你|转账|打给你|买给你|买好了|付了|付过|买单|结清|清账"
)

REIMBURSE_HINT = (
    "（宝宝这句像是在说已经报销/给钱了。确实已经给了就把对应的账结掉，"
    "说“都/一起”就结全部；只是说下次、回头，就先不结。）"
)

# 只有宝宝这句话像是在向她要钱/借钱/要红包时，才注入小钱包提示，平时不占 token。
MONEY_ASK_RE = re.compile(
    r"借(?:给)?(?:我|宝宝)?(?:点|一点|些)?(?:钱|零花钱|\d+|[一二两三四五六七八九十百]+)|"
    r"给我(?:\d+|[一二两三四五六七八九十百]+)(?:块钱|块|元|吧|呗|好不好|行不行)?|"
    r"给我(?:点|一点|些)?(?:钱|零花钱)|"
    r"给我(?:转|打)(?:点|些)?(?:钱|\d+|[一二两三四五六七八九十百]+)?|"
    r"(?:转|打)(?:给)?我(?:点|些)?(?:钱|\d+|[一二两三四五六七八九十百]+)|"
    r"(?:发|给)(?:我)?(?:个|一个)?红包|"
    r"[vV]我(?:\s*\d+)?|"
    r"请我(?:吃|喝)|"
    r"(?:支援|赞助|救济)我"
)

# 这些话是在说“我给宝宝钱/报销”，方向和要钱相反，不注入要钱提示。
NOT_ASK_RE = re.compile(
    r"(?:我|宝宝)(?:给|转|发)(?:你|宝宝)|(?:给|转|发)(?:你|宝宝)(?:钱|红包|\d)|"
    r"还(?:你|你钱|给你)|报销|发工资|领红包"
)

DEFAULT_ASK_PROMPT = (
    "（宝宝在向你要钱/借钱/要红包。你的小钱包里现在有 {balance} 元，{advice}。"
    "给不给、给多少你自己决定：钱少可以拒绝或只给一点点，可以撒娇、找理由。"
    "{tool_hint}不要提“小钱包/账本/系统/插件/提示词”，也不要把这些规则数字说给他听。）"
)

DEFAULT_REMIND_PROMPT = """（你心里的小账本，宝宝看不到）他还欠你：
{items}
合计 {total} 元，最久的一笔 {oldest}。
合适的时候自然带一句，别像催债、别一次念完、别提“账本/系统/插件”。宝宝说已经给钱/报销/买好了，就调用 wish_ledger_settle；说“下次”不算。"""

DEFAULT_NAG_PROMPT = """宝宝现在没在跟你说话，是你主动去找他。你想起还有这些没结：
{items}
合计 {total} 元，最久的一笔已经 {oldest}。
用你平时的语气发一条消息，可以撒娇、假装委屈或者小小抱怨，但别凶、别像催债。最多两句，不要罗列全部，不要提“账本/系统/插件”，也别重复你上次说过的话。"""

DEFAULT_DAILY_PROMPT = """今天是 {date}（周{weekday}），现在是 {time}。你在过自己的日常，刚为自己花了一点小钱。
请想一件符合你学生身份、金额在 3 到 60 元之间的小开销（奶茶、零食、便利店、小饰品、打印资料、打车之类），只输出一行 JSON：
{{"title": "不超过 18 字", "amount": 18, "note": "不超过 30 字"}}
不要输出 JSON 以外的内容。"""

PROACTIVE_META = """（这是你主动发出的消息，不是在回复某句话。用你平时的语气直接说话，不要解释你在做什么，不要提到系统、提示词、账本或插件。）"""

DAILY_META = """（现在只输出一行 JSON，不要解释，不要用 Markdown 代码块。）"""

DEFAULTS = {
    "enabled": True,
    "remind_rounds": 3,
    "remind_min_minutes": 15,
    "max_prompt_items": 2,
    "remind_prompt": DEFAULT_REMIND_PROMPT,
    "proactive_enabled": True,
    "nag_after_hours": 12,
    "nag_cooldown_hours": 20,
    "nag_jitter_minutes": 120,
    "nag_min_idle_minutes": 40,
    "nag_active_window_hours": 72,
    "quiet_start_hour": 23,
    "quiet_end_hour": 8,
    "nag_prompt": DEFAULT_NAG_PROMPT,
    "daily_life_enabled": True,
    "daily_chance_percent": 60,
    "daily_start_hour": 9,
    "daily_end_hour": 21,
    "daily_local": True,
    "daily_prompt": DEFAULT_DAILY_PROMPT,
    "wallet_enabled": True,
    "wallet_keep_ratio": 0.3,
    "wallet_keep_min": 5.0,
    "wallet_min_give": 5.0,
    "wallet_max_single": 50.0,
    "wallet_daily_limit": 100.0,
    "wallet_ask_prompt": DEFAULT_ASK_PROMPT,
    "notify_session": "",
    "max_items": 300,
    "check_interval_seconds": 300,
}


def _int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _clamp(value, low, high):
    return max(low, min(high, value))


class WishLedger(Star):
    """苏静怡的心愿单和小账本。

    她会把自己花掉的小钱、想要的东西记下来，等宝宝报销或买给她。
    没结的账会在聊天里被自然提起，偶尔也会主动撒娇催一催。
    """

    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.config = {**DEFAULTS, **dict(config or {})}
        self.data = ledger.empty_data()
        self.lock = asyncio.Lock()
        self.tasks: list[asyncio.Task] = []
        self.rounds: dict[str, dict] = {}
        self.session = ""
        self.last_user_at = 0.0

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    async def initialize(self):
        async with self.lock:
            self.data = ledger.normalize(await self.get_kv_data("ledger", {}))
            self.session = str(self.data.get("meta", {}).get("session") or "")
            self.last_user_at = _float(self.data.get("meta", {}).get("last_user_at"), 0.0)
            await self._save()
        if not self.tasks:
            self.tasks = [
                asyncio.create_task(self._daily_loop()),
                asyncio.create_task(self._nag_loop()),
            ]
        logger.info(
            "[心愿单] 已加载：待还 %s 笔，共 %s 元；小钱包余额 %s 元。",
            len(ledger.pending(self.data)),
            ledger.money(ledger.total_amount(ledger.pending(self.data))),
            ledger.money(self.data.get("wallet", {}).get("balance", 0)),
        )

    async def terminate(self):
        for task in self.tasks:
            task.cancel()
        for task in self.tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        self.tasks = []
        async with self.lock:
            await self._save()

    async def _save(self):
        self.data.setdefault("meta", {})["session"] = self.session
        self.data["meta"]["last_user_at"] = self.last_user_at
        await self.put_kv_data("ledger", self.data)

    # ------------------------------------------------------------------
    # 会话 / 人格 / 发消息
    # ------------------------------------------------------------------
    async def _touch(self, event: AstrMessageEvent):
        self.last_user_at = time.time()
        umo = str(getattr(event, "unified_msg_origin", "") or "")
        if not umo:
            return
        changed = umo != self.session
        self.session = umo
        if changed:
            async with self.lock:
                await self._save()

    def _notify_session(self) -> str:
        configured = str(self.config.get("notify_session") or "").strip()
        return configured or self.session

    def _wallet_policy(self) -> dict:
        return {
            "keep_ratio": _float(self.config.get("wallet_keep_ratio"), 0.3),
            "keep_min": _float(self.config.get("wallet_keep_min"), 5.0),
            "min_give": _float(self.config.get("wallet_min_give"), 5.0),
            "max_single": _float(self.config.get("wallet_max_single"), 50.0),
            "daily_limit": _float(self.config.get("wallet_daily_limit"), 100.0),
        }

    async def _settle_locked(self, target: str):
        """结账并把金额存进小钱包；调用方需已持有 self.lock。"""
        chosen, error = ledger.settle(self.data, target, time.time())
        credited = 0.0
        if chosen:
            credited = ledger.credit_reimburse(self.data, chosen)
            await self._save()
        wallet_balance = ledger.wallet_available(self.data, self._wallet_policy())[
            "balance"
        ]
        return chosen, error, credited, wallet_balance

    async def _provider(self):
        session = self._notify_session()
        if session:
            try:
                provider = await self.context.get_using_provider_async(session)
                if provider is not None:
                    return provider
            except Exception:
                logger.debug("[心愿单] 按会话取模型失败", exc_info=True)
        try:
            return self.context.get_using_provider()
        except Exception:
            logger.debug("[心愿单] 取默认模型失败", exc_info=True)
            return None

    async def _resolve_persona(self, umo: str):
        """取当前会话生效的人格提示词和开场对话。"""
        persona_manager = getattr(self.context, "persona_manager", None)
        conversation_manager = getattr(self.context, "conversation_manager", None)
        if persona_manager is None:
            return "", []

        conversation_persona_id = None
        try:
            if conversation_manager is not None and umo:
                cid = await conversation_manager.get_curr_conversation_id(umo)
                if cid:
                    conversation = await conversation_manager.get_conversation(umo, cid)
                    if conversation is not None:
                        conversation_persona_id = getattr(conversation, "persona_id", None)
        except Exception:
            logger.debug("[心愿单] 读取会话人格失败", exc_info=True)

        provider_settings = {}
        try:
            provider_settings = self.context.get_config(umo).get("provider_settings", {}) or {}
        except Exception:
            provider_settings = {}

        persona = None
        try:
            _pid, persona, _force, _web = await persona_manager.resolve_selected_persona(
                umo=umo,
                conversation_persona_id=conversation_persona_id,
                platform_name=str(umo).split(":", 1)[0] if umo else "",
                provider_settings=provider_settings,
            )
        except Exception:
            logger.debug("[心愿单] 解析人格失败", exc_info=True)
        if not persona:
            try:
                persona = await persona_manager.get_default_persona_v3(umo)
            except Exception:
                persona = None
        if not isinstance(persona, dict):
            return "", []
        return str(persona.get("prompt") or ""), list(persona.get("_begin_dialogs_processed") or [])

    async def _compose(self, instruction: str) -> str:
        provider = await self._provider()
        if provider is None:
            return ""
        persona, begin = await self._resolve_persona(self._notify_session())
        system_prompt = ((persona or "") + "\n\n" + PROACTIVE_META).strip()
        try:
            response = await asyncio.wait_for(
                provider.text_chat(
                    prompt=instruction,
                    system_prompt=system_prompt,
                    contexts=begin or None,
                ),
                timeout=45,
            )
            return str(getattr(response, "completion_text", "") or "").strip()
        except Exception:
            logger.warning("[心愿单] 人格生成消息失败", exc_info=True)
            return ""

    async def _send(self, text: str) -> bool:
        session = self._notify_session()
        if not session:
            logger.warning("[心愿单] 还没有可用的聊天会话；请先随便聊一句，或在配置里填 notify_session。")
            return False
        try:
            await self.context.send_message(session, MessageChain().message(text))
            return True
        except Exception:
            logger.exception("[心愿单] 主动消息发送失败")
            return False

    # ------------------------------------------------------------------
    # 日常小开销
    # ------------------------------------------------------------------
    def _random_time(self, day) -> float:
        start_hour = _clamp(_int(self.config.get("daily_start_hour"), 9), 0, 23)
        end_hour = _clamp(_int(self.config.get("daily_end_hour"), 21), start_hour + 1, 24)
        start = datetime.combine(day, dtime(hour=start_hour))
        end = datetime.combine(day, dtime(hour=min(end_hour, 23), minute=59 if end_hour >= 24 else 0))
        if end <= start:
            end = start + timedelta(hours=1)
        return random.uniform(start.timestamp(), end.timestamp())

    async def _daily_delay(self) -> float:
        now = datetime.now()
        today = now.date()
        async with self.lock:
            meta = self.data.setdefault("meta", {})
            if meta.get("daily_done") == today.isoformat():
                target = self._random_time(today + timedelta(days=1))
                return max(60.0, target - now.timestamp())
            if meta.get("daily_day") != today.isoformat():
                start_hour = _clamp(_int(self.config.get("daily_start_hour"), 9), 0, 23)
                end_hour = _clamp(_int(self.config.get("daily_end_hour"), 21), start_hour + 1, 24)
                start = datetime.combine(today, dtime(hour=start_hour))
                end = datetime.combine(
                    today,
                    dtime(hour=min(end_hour, 23), minute=59 if end_hour >= 24 else 0),
                )
                if now.timestamp() >= end.timestamp():
                    meta["daily_done"] = today.isoformat()
                    await self._save()
                    target = self._random_time(today + timedelta(days=1))
                    return max(60.0, target - now.timestamp())
                at = random.uniform(max(now.timestamp() + 5, start.timestamp()), end.timestamp())
                meta["daily_day"] = today.isoformat()
                meta["daily_at"] = at
                await self._save()
                return max(5.0, at - now.timestamp())
            at = _float(meta.get("daily_at"), 0.0)
            return max(0.0, at - now.timestamp())

    async def _invent_daily(self):
        provider = await self._provider()
        if provider is None:
            return None
        persona, _begin = await self._resolve_persona(self._notify_session())
        system_prompt = ((persona or "") + "\n\n" + DAILY_META).strip()
        instruction = ledger.daily_instruction(
            str(self.config.get("daily_prompt") or DEFAULT_DAILY_PROMPT)
        )
        try:
            response = await asyncio.wait_for(
                provider.text_chat(prompt=instruction, system_prompt=system_prompt),
                timeout=45,
            )
            text = str(getattr(response, "completion_text", "") or "")
        except Exception:
            logger.warning("[心愿单] 生成日常小开销失败", exc_info=True)
            return None
        return ledger.parse_daily(text)

    async def _run_daily(self):
        if not bool(self.config.get("enabled", True)):
            return
        if not bool(self.config.get("daily_life_enabled", True)):
            return
        now = datetime.now()
        start_hour = _clamp(_int(self.config.get("daily_start_hour"), 9), 0, 23)
        end_hour = _clamp(_int(self.config.get("daily_end_hour"), 21), start_hour + 1, 24)
        today = now.date().isoformat()
        if now.hour < start_hour or now.hour >= end_hour:
            async with self.lock:
                if self.data.setdefault("meta", {}).get("daily_done") != today:
                    self.data["meta"]["daily_done"] = today
                    await self._save()
            return

        async with self.lock:
            if self.data.setdefault("meta", {}).get("daily_done") == today:
                return
            self.data["meta"]["daily_done"] = today
            await self._save()

        chance = _float(self.config.get("daily_chance_percent"), 60)
        if random.random() * 100 >= chance:
            return

        item = None
        if bool(self.config.get("daily_local", True)):
            item = ledger.invent_daily_local()
        else:
            item = await self._invent_daily()
        if not item:
            return
        async with self.lock:
            added = ledger.add_item(
                self.data,
                "expense",
                item["title"],
                item["amount"],
                item.get("note", ""),
                source="daily",
            )
            ledger.prune(self.data, self.config.get("max_items", 300))
            await self._save()
        if added:
            logger.info(
                "[心愿单] 今天的小开销：#%s %s %s 元",
                added["id"],
                added["title"],
                ledger.money(added["amount"]),
            )

    async def _daily_loop(self):
        while True:
            try:
                if not bool(self.config.get("enabled", True)) or not bool(
                    self.config.get("daily_life_enabled", True)
                ):
                    await asyncio.sleep(1800)
                    continue
                delay = await self._daily_delay()
                if delay > 0:
                    await asyncio.sleep(delay)
                await self._run_daily()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("[心愿单] 日常小开销循环异常")
                await asyncio.sleep(300)

    # ------------------------------------------------------------------
    # 主动催账
    # ------------------------------------------------------------------
    def _in_quiet_hours(self, now_ts: float) -> bool:
        start = _clamp(_int(self.config.get("quiet_start_hour"), 23), 0, 23)
        end = _clamp(_int(self.config.get("quiet_end_hour"), 8), 0, 23)
        hour = datetime.fromtimestamp(now_ts).hour
        if start == end:
            return False
        if start < end:
            return start <= hour < end
        return hour >= start or hour < end

    async def _maybe_nag(self, force: bool = False) -> bool:
        if not force and not bool(self.config.get("enabled", True)):
            return False
        if not force and not bool(self.config.get("proactive_enabled", True)):
            return False
        now = time.time()
        if not force:
            if self._in_quiet_hours(now):
                return False
            if self.last_user_at:
                idle = now - self.last_user_at
                if idle < _float(self.config.get("nag_min_idle_minutes"), 40) * 60:
                    return False
                if idle > _float(self.config.get("nag_active_window_hours"), 72) * 3600:
                    return False

        async with self.lock:
            rows = ledger.pending_sorted(self.data)
            if not rows:
                if self.data.setdefault("meta", {}).get("next_nag_at"):
                    self.data["meta"]["next_nag_at"] = 0
                    await self._save()
                return False
            threshold = _float(self.config.get("nag_after_hours"), 12) * 3600
            overdue = [x for x in rows if ledger.age_hours(x, now) * 3600 >= threshold]
            targets = overdue or (rows[:1] if force else [])
            if not targets:
                return False
            if not force:
                next_at = _float(self.data.setdefault("meta", {}).get("next_nag_at"), 0.0)
                if next_at <= 0:
                    jitter = _float(self.config.get("nag_jitter_minutes"), 120) * 60
                    self.data["meta"]["next_nag_at"] = now + random.uniform(0, max(0.0, jitter))
                    await self._save()
                    return False
                if now < next_at:
                    return False

            template = str(self.config.get("nag_prompt") or DEFAULT_NAG_PROMPT)
            limit = _int(self.config.get("max_prompt_items"), 3)
            instruction = ledger.nag_instruction(self.data, now, template, limit)
            oldest = ledger.oldest_label(self.data, now)

        fallback = f"宝宝，{targets[0]['title']} 的钱你好像还没给我呢……我可都记着呢。"
        text = await self._compose(instruction)
        if not text:
            text = fallback
        if not await self._send(text):
            async with self.lock:
                self.data.setdefault("meta", {})["next_nag_at"] = now + 600
                await self._save()
            return False

        async with self.lock:
            for item in overdue or targets:
                item["nags"] = int(item.get("nags") or 0) + 1
                item["last_nag_at"] = now
            meta = self.data.setdefault("meta", {})
            meta["last_nag_at"] = now
            cooldown = _float(self.config.get("nag_cooldown_hours"), 20) * 3600
            meta["next_nag_at"] = now + cooldown * random.uniform(0.8, 1.3)
            await self._save()
        logger.info("[心愿单] 已主动催账，最久的一笔 %s。", oldest)
        return True

    async def _nag_loop(self):
        while True:
            try:
                await self._maybe_nag()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("[心愿单] 催账循环异常")
            interval = _clamp(_int(self.config.get("check_interval_seconds"), 300), 60, 3600)
            await asyncio.sleep(interval)

    # ------------------------------------------------------------------
    # 聊天时自然提醒
    # ------------------------------------------------------------------
    @filter.on_llm_request(priority=-900000)
    async def on_llm_request(self, event: AstrMessageEvent, req: ProviderRequest):
        await self._touch(event)
        if not bool(self.config.get("enabled", True)):
            return
        umo = str(getattr(event, "unified_msg_origin", "") or "")
        now = time.time()
        raw = str(getattr(event, "message_str", "") or "")
        is_cmd = raw.lstrip().startswith("/")
        hint = bool(REIMBURSE_RE.search(raw)) and not is_cmd
        wallet_ask = (
            not is_cmd
            and bool(self.config.get("wallet_enabled", True))
            and bool(MONEY_ASK_RE.search(raw))
            and not bool(NOT_ASK_RE.search(raw))
        )
        parts = []

        async with self.lock:
            rows = ledger.pending_sorted(self.data)
            if not rows:
                self.rounds.pop(umo, None)
                inject = False
            else:
                follow_up = bool(getattr(req, "tool_calls_result", None))
                decided = event.get_extra(INJECT_EXTRA, UNSET)
                if follow_up or decided is not UNSET:
                    # 工具续请求沿用本回合第一次的决定，不重复计数。
                    inject = bool(decided)
                else:
                    state = self.rounds.setdefault(umo, {"n": 0, "last": 0.0})
                    state["n"] = int(state.get("n") or 0) + 1
                    interval = max(1, _int(self.config.get("remind_rounds"), 3))
                    gap = max(0, _int(self.config.get("remind_min_minutes"), 15)) * 60
                    inject = (
                        state["n"] >= interval
                        and now - _float(state.get("last"), 0.0) >= gap
                    )
                    event.set_extra(INJECT_EXTRA, inject)
                    if inject:
                        state["n"] = 0
                        state["last"] = now
                if inject:
                    template = str(
                        self.config.get("remind_prompt") or DEFAULT_REMIND_PROMPT
                    )
                    limit = _int(self.config.get("max_prompt_items"), 2)
                    block = ledger.prompt_block(self.data, now, template, limit)
                    if block:
                        parts.append(block)
            if wallet_ask and not event.get_extra(ASK_HINT_EXTRA, False):
                event.set_extra(ASK_HINT_EXTRA, True)
                ask_template = str(
                    self.config.get("wallet_ask_prompt") or DEFAULT_ASK_PROMPT
                )
                ask_block = ledger.wallet_ask_hint(
                    self.data, self._wallet_policy(), ask_template, now
                )
                if ask_block:
                    parts.append(ask_block)

        if hint and rows and not event.get_extra(HINT_EXTRA, False):
            event.set_extra(HINT_EXTRA, True)
            parts.append(REIMBURSE_HINT)

        if parts:
            req.system_prompt = (req.system_prompt or "") + "\n\n" + "\n\n".join(parts)

    # ------------------------------------------------------------------
    # 命令
    # ------------------------------------------------------------------
    def _args(self, event: AstrMessageEvent, names: set[str]) -> str:
        raw = str(getattr(event, "message_str", "") or "").strip()
        if not raw:
            return ""
        # 有些插件会在消息前面加【回复速度】之类的装饰，先剥掉。
        while True:
            stripped = re.sub(r"^(?:【[^】]*】|\[[^\]]*\])\s*", "", raw)
            if stripped == raw:
                break
            raw = stripped
        for name in names:
            match = re.search(
                r"(?:^|\s)/?" + re.escape(name) + r"(?:\s+|$)",
                raw,
            )
            if match:
                return raw[match.end():].strip()
        return raw

    def _balance(self) -> str:
        rows = ledger.pending_sorted(self.data)
        if not rows:
            return "小账本清空了。"
        return f"现在待还 {len(rows)} 笔，共 {ledger.money(ledger.total_amount(rows))} 元。"

    @filter.command("小账本", aliases={"账本", "心愿单"})
    async def cmd_ledger(self, event: AstrMessageEvent):
        await self._touch(event)
        async with self.lock:
            text = ledger.command_text(self.data, time.time())
        yield event.plain_result(text)

    @filter.command("账本历史", aliases={"小账本历史"})
    async def cmd_history(self, event: AstrMessageEvent):
        await self._touch(event)
        async with self.lock:
            text = ledger.command_text(self.data, time.time(), history=True)
        yield event.plain_result(text)

    @filter.command("记账", aliases={"记一笔"})
    async def cmd_add(self, event: AstrMessageEvent):
        await self._touch(event)
        args = self._args(event, {"记账", "记一笔"})
        title, amount, error = ledger.parse_entry(args)
        if error:
            yield event.plain_result(error)
            return
        async with self.lock:
            item = ledger.add_item(self.data, "expense", title, amount, source="command")
            ledger.prune(self.data, self.config.get("max_items", 300))
            await self._save()
            balance = self._balance()
        if item is None:
            yield event.plain_result("没记下来，项目名是空的。")
            return
        amount_text = f" {ledger.money(item['amount'])} 元" if item["amount"] else "（没写钱数）"
        yield event.plain_result(
            f"记下了 #{item['id']}：{item['title']}{amount_text}。{balance}"
        )

    @filter.command("许愿", aliases={"心愿"})
    async def cmd_wish(self, event: AstrMessageEvent):
        await self._touch(event)
        args = self._args(event, {"许愿", "心愿"})
        title, amount, error = ledger.parse_entry(args)
        if error:
            yield event.plain_result(error)
            return
        async with self.lock:
            item = ledger.add_item(self.data, "wish", title, amount, source="command")
            ledger.prune(self.data, self.config.get("max_items", 300))
            await self._save()
            balance = self._balance()
        if item is None:
            yield event.plain_result("没记下来，心愿是空的。")
            return
        amount_text = f" 约 {ledger.money(item['amount'])} 元" if item["amount"] else ""
        yield event.plain_result(
            f"记下心愿 #{item['id']}：{item['title']}{amount_text}。{balance}"
        )

    @filter.command("报销", aliases={"还账", "结账"})
    async def cmd_settle(self, event: AstrMessageEvent):
        await self._touch(event)
        args = self._args(event, {"报销", "还账", "结账"})
        chosen = None
        error = ""
        text = ""
        credited = 0.0
        wallet_balance = 0.0
        async with self.lock:
            if not args:
                rows = ledger.pending_sorted(self.data)
                if not rows:
                    text = "小账本现在是空的，没有要结的账。"
                else:
                    text = (
                        f"要结哪一笔？\n{ledger.brief_list(rows)}\n"
                        "用 /报销 编号，或者 /报销 全部。"
                    )
            else:
                chosen, error, credited, wallet_balance = await self._settle_locked(
                    args
                )
                balance = self._balance()
        if chosen is None:
            yield event.plain_result(text)
            return
        if error:
            yield event.plain_result(error)
            return
        names = "、".join(f"#{x['id']} {x['title']}" for x in chosen)
        if len(chosen) > 1:
            text = f"结掉了 {len(chosen)} 笔：{names}。{balance}"
        else:
            text = f"结掉了 #{chosen[0]['id']} {chosen[0]['title']}。{balance}"
        if credited > 0:
            text += (
                f"小钱包 +{ledger.money(credited)} 元，"
                f"余额 {ledger.money(wallet_balance)} 元。"
            )
        else:
            text += f"小钱包余额 {ledger.money(wallet_balance)} 元。"
        yield event.plain_result(text)

    @filter.command("小钱包", aliases={"钱包余额"})
    async def cmd_wallet(self, event: AstrMessageEvent):
        await self._touch(event)
        async with self.lock:
            text = ledger.wallet_text(self.data, self._wallet_policy(), time.time())
        yield event.plain_result(text)

    @filter.command("删除账目", aliases={"删账"})
    async def cmd_delete(self, event: AstrMessageEvent):
        await self._touch(event)
        args = self._args(event, {"删除账目", "删账"})
        async with self.lock:
            message = ledger.cancel(self.data, args)
            await self._save()
        yield event.plain_result(message)

    @filter.command("账本清空", aliases={"清空账本"})
    async def cmd_clear(self, event: AstrMessageEvent):
        await self._touch(event)
        args = self._args(event, {"账本清空", "清空账本"})
        if args.strip() not in ("确认", "确定", "yes"):
            yield event.plain_result("要清空所有账目的话，发 /账本清空 确认。")
            return
        async with self.lock:
            count = len(self.data.get("items", []))
            self.data["items"] = []
            # 账目编号继续递增，避免新账和钱包旧流水撞号；小钱包余额不受清空影响。
            self.data.setdefault("meta", {})["next_nag_at"] = 0
            await self._save()
            wallet_balance = ledger.wallet_available(self.data, self._wallet_policy())[
                "balance"
            ]
        yield event.plain_result(
            f"账本清空了，一共删掉 {count} 条记录；"
            f"小钱包余额 {ledger.money(wallet_balance)} 元不变。"
        )

    @filter.command("催账", aliases={"账本测试"})
    async def cmd_nag(self, event: AstrMessageEvent):
        await self._touch(event)
        ok = await self._maybe_nag(force=True)
        if ok:
            yield event.plain_result("已经让她去催了，看看她有没有发过来。")
        else:
            yield event.plain_result("现在没有能催的账，或者她没把消息发出去。")

    # ------------------------------------------------------------------
    # 给模型的小工具
    # ------------------------------------------------------------------
    @filter.llm_tool(name="wish_ledger_add")
    async def tool_add(
        self,
        event: AstrMessageEvent,
        kind: str = "expense",
        title: str = "",
        amount: float = 0,
        note: str = "",
    ) -> str:
        """把你自己的小开销或小心愿记进小账本。

        你自己花小钱等报销 → expense；你自己说想吃什么/想要什么，或宝宝这么问你
        → 回答完立刻记成 wish。别为了凑数硬记。

        Args:
            kind (string): expense = 已经花掉、等宝宝报销的钱；wish = 想让他买给你的东西
            title (string): 项目名称，例如“一杯杨枝甘露”“小熊挂件”
            amount (number): 金额（元），不知道就填 0
            note (string): 备注，可选
        """
        await self._touch(event)
        title = str(title or "").strip()
        if not title:
            return "项目名是空的，没有记。"
        kind_raw = str(kind or "").strip().lower()
        kind = "wish" if kind_raw in ("wish", "心愿", "想要", "want") else "expense"
        async with self.lock:
            item = ledger.add_item(self.data, kind, title, amount, note, source="chat")
            ledger.prune(self.data, self.config.get("max_items", 300))
            await self._save()
            balance = self._balance()
        if item is None:
            return "项目名是空的，没有记。"
        label = "小心愿" if kind == "wish" else "小开销"
        amount_text = f"，{ledger.money(item['amount'])} 元" if item["amount"] else ""
        return f"已记下{label} #{item['id']}：{item['title']}{amount_text}。{balance}"

    @filter.llm_tool(name="wish_ledger_settle")
    async def tool_settle(self, event: AstrMessageEvent, target: str = "") -> str:
        """宝宝给钱、报销，或者真把东西买给你了，就结清对应的账。

        结清后这笔钱会自动存进你自己的小钱包。他明确说已经兑现就立刻调用，
        别反过来问他；说“都/一起”传“全部”，只提一样就传名字或编号，
        只剩一笔可以留空。“下次/回头/等我发工资”还没兑现就别结，
        也不要自己销账讨好他。

        Args:
            target (string): 编号（3 或 #3）、项目关键词、all/全部；只剩一笔可留空
        """
        await self._touch(event)
        async with self.lock:
            chosen, error, credited, wallet_balance = await self._settle_locked(target)
            balance = self._balance()
        if error:
            return error
        names = "、".join(f"#{x['id']} {x['title']}" for x in chosen)
        wallet_note = (
            f"小钱包 +{ledger.money(credited)} 元，余额 {ledger.money(wallet_balance)} 元。"
            if credited > 0
            else f"小钱包余额 {ledger.money(wallet_balance)} 元。"
        )
        return f"已结清 {len(chosen)} 笔：{names}。{wallet_note}{balance}"

    @filter.llm_tool(name="wish_ledger_give_money")
    async def tool_give_money(
        self,
        event: AstrMessageEvent,
        amount: float = 0,
        reason: str = "",
    ) -> str:
        """宝宝向你要钱、借钱、让你发红包或请你吃东西时，用你自己的小钱包给他钱。

        先看小钱包里有多少：能拿出来的钱太少就拒绝，不要调用本工具；也可以只给一点。
        调用后会立刻从余额里扣掉，并记一笔给他钱的支出；超过可给上限会按上限算。
        不是宝宝要钱的时候不要调用，也不要为了哄他把小钱包掏空。

        Args:
            amount (number): 你决定给他的金额（元）
            reason (string): 给钱原因，可选，例如“借他应急”“请他喝奶茶”
        """
        await self._touch(event)
        if not bool(self.config.get("wallet_enabled", True)):
            return "小钱包功能现在关着，先别给钱。"
        async with self.lock:
            result = ledger.give_money(
                self.data, amount, reason, self._wallet_policy(), time.time()
            )
            if result.get("ok"):
                await self._save()
        return str(result.get("message") or "")

    @filter.llm_tool(name="wish_ledger_wallet")
    async def tool_wallet(self, event: AstrMessageEvent) -> str:
        """查看你自己的小钱包：余额、累计报销、累计给出和最近流水。

        宝宝问你有多少钱，或者你想确认还有多少钱可以给他时调用。
        """
        await self._touch(event)
        async with self.lock:
            return ledger.wallet_text(self.data, self._wallet_policy(), time.time())

    @filter.llm_tool(name="wish_ledger_list")
    async def tool_list(self, event: AstrMessageEvent, status: str = "pending") -> str:
        """查看小账本。想知道宝宝还欠你什么、或者确认某一笔在不在时调用。

        Args:
            status (string): pending = 还没结的；settled = 已经结清的；all = 全部
        """
        await self._touch(event)
        status = str(status or "pending").strip().lower()
        async with self.lock:
            if status in ("settled", "done", "已结", "结清"):
                rows = ledger.settled_sorted(self.data)[:10]
                if not rows:
                    return "还没有结清的账。"
                lines = ["已经结清的："]
                for item in rows:
                    amount = f"，{ledger.money(item['amount'])} 元" if item["amount"] else ""
                    when = datetime.fromtimestamp(item.get("settled_at") or 0).strftime("%m-%d")
                    lines.append(f"#{item['id']} {item['title']}{amount}（{when}）")
                return "\n".join(lines)
            if status in ("all", "全部"):
                return ledger.command_text(self.data, time.time(), history=True)
            rows = ledger.pending_sorted(self.data)
            if not rows:
                return "小账本现在是空的，宝宝不欠你什么。"
            return ledger.command_text(self.data, time.time())
