"""Agent sikli: model → asbob chaqiruvlari → natijalar → model ... → yakuniy javob.

Sikl alohida asyncio vazifasida ishlaydi va hodisalarni navbatga qo'yadi: shuning uchun asbob ishlab
turganda ham ruxsat so'rovi / todo yangilanishi darhol mijozga yetadi.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import traceback
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

from elnazariy.agent.context import estimate_tokens
from elnazariy.agent.discipline import (
    ERROR_REPORT,
    EXEC_RUN,
    REPRODUCE,
    VERIFY,
    VERIFY_FAILED,
    file_key,
    is_code,
    output_notes,
    run_failed,
)
from elnazariy.agent.events import (
    Done,
    Error,
    Event,
    Step,
    TextDelta,
    Thinking,
    ToolEnd,
    ToolStart,
    Usage,
)
from elnazariy.agent.understand import annotate
from elnazariy.config import Settings
from elnazariy.llm.ollama import OllamaUnavailable
from elnazariy.tools.paths import _inside, desktop_dir
from elnazariy.tools.registry import Registry, ToolContext
from elnazariy.tools.uzbek import looks_uzbek, normalize_uz

Emit = Callable[[Event], Awaitable[None]]
RETRY_UZ = ("Javobing oʻzbek tilida emas. Xuddi shu javobni faqat oʻzbek tilida (lotin yozuvida) qayta yoz. "
            "Bilmagan narsangni uydirma.")
RETRY_CLAIM = ("Sen oʻzgartirdim/yaratdim deb aytding, lekin bu navbatda hech qanday faylni oʻzgartirmading "
               "(edit_file, write_file va h.k. chaqirilmadi). Agar oʻzgartirish kerak boʻlsa, hozir asbob bilan "
               "haqiqatan bajar va tekshir. Kerak boʻlmasa — nima qilganingni rostini ayt.")
NUDGE_TEXT = {"uz": RETRY_UZ, "claim": RETRY_CLAIM, "verify": VERIFY, "verify_failed": VERIFY_FAILED}
NUDGES = tuple(NUDGE_TEXT.values())  # loop qoʻshadigan «user» tuzatishlari — server ularni haqiqiy savol deb sanamaydi
STEP_TEXT = {"verify": "Tekshiruv: kod hali ishga tushirilmagan — ishga tushirib tekshirilmoqda",
             "verify_failed": "Tekshiruv: oxirgi ishga tushirishda xato — tuzatilmoqda",
             "reproduce": "Avval xato qayta koʻrilmoqda (dastur ishga tushiriladi)",
             "claim": "Tekshiruv: «oʻzgartirdim» deyildi, lekin fayl oʻzgarmagan"}
CODE_WRITERS = {"write_file", "edit_file"}
LESSON_KINDS = {"reproduce", "verify", "verify_failed", "read_before_write"}
INTERRUPTED = "[Bu vazifa toʻxtatildi va tugallanmadi. Keyingi xabar — yangi koʻrsatma, avval oʻshani bajar.]"
REPEATED = ("[Bu chaqiruv shu navbatda aynan shu argumentlar bilan allaqachon bajarilgan — natija oʻzgarmaydi. "
            "Takrorlama: boshqa yoʻl tanla yoki foydalanuvchiga ayt.]\n")
EMPTY = re.compile(r"^(Hech narsa topilmadi|Papka topilmadi|Fayl topilmadi|Topilmadi)", re.IGNORECASE)
EMPTY_LIMIT = 3
STOP_SEARCH = ("\n\n[{n} ta qidiruv ketma-ket natija bermadi. Qidirishni toʻxtat. Agar foydalanuvchi yangi narsa "
               "yaratishni yoki taxminiy maʼlumot soʻragan boʻlsa — oʻzing yarat. Aks holda topilmaganini qisqa "
               "ayt va aniq joyini soʻra.]")
DESKTOP_WORDS = re.compile(r"\bish\s*stol", re.IGNORECASE)
WRONG_PLACE = ("\n\n[Diqqat: foydalanuvchi ish stolida soʻragan, lekin bu {path} — ish stolida emas. "
               "Ish stoli: {desktop}. Toʻgʻri joyga qayta yarating.]")


def _written_path(args: dict, workspace) -> Path | None:
    raw = args.get("path") or args.get("out_path")
    if not raw:
        return None
    p = Path(os.path.expanduser(str(raw)))
    return (p if p.is_absolute() else Path(workspace) / p).resolve()


WRITTEN_ROWS = re.compile(r"(\d+) ta maʼlumot qatori")
COUNT_MISMATCH = ("\n\n[Diqqat: foydalanuvchi {want} ta soʻragan, siz {got} ta maʼlumot qatori yozdingiz. "
                  "Aynan {want} ta qilib qayta yozing.]")
_COUNT = re.compile(r"(?<![\d.,:/-])(\d{1,4})(?![\d.,:/-])\s*(?:ta\b|nafar\b)?")


_ADDING = re.compile(r"\b(yana|qo[ʻ'‘’`]?sh|ko[ʻ'‘’`]?paytir|oxiriga|davom)", re.IGNORECASE)


def requested_count(text: str) -> int | None:
    """So'rovdagi yagona son (2..1000) — masalan "10 ta xodim". Bir nechta son bo'lsa — noaniq, None.

    Qo'shish so'rovida ("yana 3 ta qo'sh") son jami qatorlar emas — tekshirilmaydi. Audit: eslatma modelni
    asl 5 qatorni o'chirib, faqat 3 tasini qoldirishga undagan (ma'lumot yo'qolgan)."""
    if _ADDING.search(text):
        return None
    nums = {int(m.group(1)) for m in _COUNT.finditer(text)}
    if len(nums) != 1:
        return None
    n = nums.pop()
    return n if 2 <= n <= 1000 else None


CLAIMED_CHANGE = re.compile(
    r"\b(tuzatdim|tuzatildi|yaratdim|yaratildi|yozdim|saqladim|saqlandi|oʻzgartirdim|oʻzgartirildi|"
    r"qoʻshdim|oʻchirdim|tahrirladim|yangiladim)\b", re.IGNORECASE)


class Agent:
    def __init__(
        self,
        settings: Settings,
        llm,
        registry: Registry,
        ctx_factory: Callable[[Emit], ToolContext],
        system_prompt: Callable[[], str] | None = None,
        trim: Callable[..., list[dict]] | None = None,
        context: Callable[[], str] | None = None,
        inherit_turn_id: bool = False,
        fixed_tokens: int = 0,
        lessons: Callable[[str], str] | None = None,
        on_lessons: Callable[[str, list[str]], None] | None = None,
    ):
        self.on_lessons = on_lessons  # navbatda ishlagan tuzatishlar → saboq sifatida saqlash
        self.lessons = lessons  # oldingi xatolardan saboqlar (agent/lessons.py) — context() xabariga qoʻshiladi
        self.seen_files: set[str] = set()  # shu suhbatda oʻqilgan/yozilgan fayllar (read-before-write)
        self.last_lessons: list[str] = []  # shu navbatda ishlagan tuzatishlar (saboq yozish uchun)
        self.fixed_tokens = fixed_tokens  # statik prompt + asboblar sxemasi (taxminiy tokenlar)
        self.settings = settings
        self.llm = llm
        self.registry = registry
        self.ctx_factory = ctx_factory
        self.system_prompt = system_prompt or (lambda: "")  # o'zgarmaydigan qism (Ollama keshida qoladi)
        self.context = context  # o'zgaruvchan qism: sana, papka, xotira (ikkinchi system xabari)
        self.trim = trim or (lambda h, extra=0: h)
        self.history: list[dict] = []
        # delegate yordamchisi: ota navbatning turn_id si saqlanadi (bitta so'rov = bitta navbat, undo uchun)
        self.inherit_turn_id = inherit_turn_id

    def reset(self) -> None:
        self.history = []
        self.seen_files.clear()

    def load_history(self, messages: list[dict]) -> None:
        """Eski (yopilmagan) uzilgan navbatlarni ham tuzatadi: asbob natijasidan keyin darhol yangi savol
        kelsa, model eski qidiruvni davom ettirardi (2026-11-25 suhbati)."""
        out: list[dict] = []
        for m in messages:
            if m.get("role") == "user" and out and _unclosed(out[-1]):
                out.append({"role": "assistant", "content": INTERRUPTED})
            out.append(m)
        self.history = out

    def close_turn(self) -> None:
        """Navbat javobsiz tugasa (to'xtatildi, xato, qadam chegarasi) — tarixga yopuvchi xabar."""
        if self.history and _unclosed(self.history[-1]):
            self.history.append({"role": "assistant", "content": INTERRUPTED})

    async def run(self, user_text: str, images: list[str] | None = None) -> AsyncIterator[Event]:
        queue: asyncio.Queue[Event] = asyncio.Queue()

        async def emit(event: Event) -> None:
            await queue.put(event)

        ctx = self.ctx_factory(emit)
        ctx.agent = self
        ctx.seen = self.seen_files
        task = asyncio.create_task(self._guarded_loop(user_text, ctx, emit, images))
        try:
            while True:
                event = await queue.get()
                yield event
                if isinstance(event, (Done, Error)):
                    break
            await task
        finally:
            if not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass
            self.close_turn()

    async def _guarded_loop(self, user_text: str, ctx: ToolContext, emit: Emit, images=None) -> None:
        try:
            await self._loop(user_text, ctx, emit, images)
        except asyncio.CancelledError:
            raise
        except OllamaUnavailable as e:
            await emit(Error(str(e)))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            await emit(Error(f"Ichki xato ({type(e).__name__}): {e}"))

    async def _loop(self, user_text: str, ctx: ToolContext, emit: Emit, images=None) -> None:
        if not (self.inherit_turn_id and ctx.turn_id):
            ctx.turn_id = uuid.uuid4().hex[:12]  # checkpointlar navbat bo'yicha guruhlanadi (undo_changes)
        message = {"role": "user", "content": annotate(user_text)}
        if images:
            message["images"] = list(images)  # yo'llar; base64 ga Ollama mijozi o'giradi
        self.history.append(message)
        max_steps = self.settings.max_steps
        spans: list[int] = []  # tuzatish so'rovlari qo'shilgan joylar — Done da tarixdan o'chiriladi
        nudged: set[str] = set()  # har tur tuzatish navbatda bir martalik (sikl bo'lmasin)
        changed = False  # shu navbatda fayl/tizim haqiqatan o'zgartirildimi (write/exec asbobi muvaffaqiyatli)
        done_calls: dict[str, str] = {}  # shu navbatdagi o'qish chaqiruvlari → natija (takrorni oldini olish)
        empty_streak = 0
        wanted = requested_count(user_text)
        wants_desktop = bool(DESKTOP_WORDS.search(user_text))
        reports_error = bool(ERROR_REPORT.search(user_text))
        ran_exec = False  # shu navbatda dastur/test ishga tushirildimi
        code_dirty = False  # kod yozildi, lekin keyin muvaffaqiyatli ishga tushirilmadi
        last_run_failed = False
        touched_code = False  # shu navbatda kod fayli yozildimi (VERIFY_FAILED faqat shunda)
        self.last_lessons = []
        lesson_text = ""
        if self.lessons is not None:
            try:
                lesson_text = self.lessons(user_text.split("\n\n[")[0])  # biriktirma izohisiz
            except Exception:  # noqa: BLE001 — saboqlar ixtiyoriy, xatosi navbatni buzmasin
                lesson_text = ""
        for _ in range(max_steps):
            messages = [{"role": "system", "content": self.system_prompt()}]
            extra = 0
            if self.context is not None or lesson_text:
                base = self.context() if self.context is not None else ""
                ctx_msg = {"role": "system", "content": base + (f"\n\n{lesson_text}" if lesson_text else "")}
                messages.append(ctx_msg)
                extra = estimate_tokens([ctx_msg])  # har qadamda yuboriladi — tarix byudjetidan ayiriladi
            trimmed = self.trim(self.history, extra)
            messages += trimmed
            # statik prompt fixed ichida; context() xabari esa har qadamda yuboriladi — hisobga olinadi
            await emit(Usage(estimate_tokens(messages[1:]) + self.fixed_tokens, self.settings.num_ctx))
            text, calls = "", []
            async for chunk in self.llm.chat(messages, self.registry.schemas()):
                if chunk.thinking:
                    await emit(Thinking(chunk.thinking))
                if chunk.text:
                    text += chunk.text
                    await emit(TextDelta(chunk.text))
                calls.extend(chunk.tool_calls)

            if not calls:
                final = normalize_uz(text.strip())
                kind = None
                if not looks_uzbek(final) and "uz" not in nudged:
                    # eval: kichik model ba'zan turkcha/inglizcha uydiradi — bir marta o'zbekcha qayta yozdiramiz
                    kind = "uz"
                elif not changed and CLAIMED_CHANGE.search(final) and "claim" not in nudged:
                    # eval: model "tuzatdim" dedi, lekin hech narsani o'zgartirmadi
                    kind = "claim"
                elif last_run_failed and touched_code and "verify_failed" not in nudged:
                    # eval kod_xato: oxirgi ishga tushirish xato bergan, lekin model «tayyor» dedi
                    kind = "verify_failed"
                elif code_dirty and "verify" not in nudged and "verify_failed" not in nudged:
                    # eval kod_xato/kod_cli: kod yozildi, ishga tushirilmadi yoki natija tekshirilmadi
                    kind = "verify"
                if kind:
                    nudged.add(kind)
                    if kind in STEP_TEXT:
                        await emit(Step(STEP_TEXT[kind]))
                    spans.append(len(self.history))
                    self.history += [{"role": "assistant", "content": final}, {"role": "user", "content": NUDGE_TEXT[kind]}]
                    continue
                for at in reversed(spans):
                    del self.history[at:at + 2]  # rad etilgan javob va tuzatish so'rovi tarixda qolmaydi
                self.history.append({"role": "assistant", "content": final})
                # tuzatish ishlagan bo'lsa (kod oxirida muvaffaqiyatli ishladi) — saboq sifatida yoziladi
                if not code_dirty and not last_run_failed and (ran_exec or nudged == {"read_before_write"}):
                    self.last_lessons = sorted(nudged & LESSON_KINDS)
                    if self.last_lessons and self.on_lessons is not None:
                        try:
                            self.on_lessons(user_text, self.last_lessons)
                        except Exception:  # noqa: BLE001 — saboq yozilmasa ham javob yetkaziladi
                            traceback.print_exc()
                await emit(Done(final))
                return

            self.history.append({
                "role": "assistant",
                "content": text,
                "tool_calls": [{"function": {"name": c.name, "arguments": c.arguments}} for c in calls],
            })

            for call in calls:
                await emit(ToolStart(call.id, call.name, call.arguments))
                spec = self.registry.spec(call.name)
                key = f"{call.name}:{json.dumps(call.arguments, sort_keys=True, ensure_ascii=False)}"
                is_read = spec is not None and spec.risk == "read"
                is_write = call.name in CODE_WRITERS  # faqat matn/kod yozuvchilar (pdf_export, git emas)
                target = _written_path(call.arguments, ctx.workspace) if is_write else None
                if is_read and key in done_calls:
                    # eval/suhbat: model bir xil qidiruvni ketma-ket takrorlardi — qayta bajarmaymiz
                    raw = done_calls[key]
                    ok, output, out_files = True, REPEATED + raw, []
                elif (reports_error and is_write and is_code(target) and target.exists() and not ran_exec
                      and "reproduce" not in nudged):
                    # eval kod_xato: model xatoni ishga tushirib koʻrmasdan main.py ni butunlay qayta yozdi
                    nudged.add("reproduce")
                    await emit(Step(STEP_TEXT["reproduce"]))
                    ok, raw, out_files = False, REPRODUCE, []
                    output = raw
                else:
                    result = await self.registry.call(call.name, call.arguments, ctx)
                    ok, raw, out_files = result.ok, result.output, result.files
                    output = raw
                    if result.ok and spec is not None and spec.risk in ("write", "exec"):
                        changed = True
                        done_calls.clear()  # tizim o'zgardi — oldingi o'qishlar eskirgan
                    elif is_read:
                        done_calls[key] = raw
                    if not result.ok and is_write and "oʻqilmagan" in raw:
                        nudged.add("read_before_write")
                    if result.ok and is_write and is_code(target):
                        code_dirty = touched_code = True
                    if result.ok and spec is not None and spec.risk in ("write", "exec"):
                        # agent oʻzi yaratgan fayllar (excel_write, run_python ...) — keyin ustidan yozish mumkin
                        for f in result.files or []:
                            fp = Path(f) if Path(f).is_absolute() else Path(ctx.workspace) / f
                            self.seen_files.add(file_key(fp.resolve()))
                    if call.name in EXEC_RUN:
                        ran_exec = True
                        last_run_failed = run_failed(result.ok, raw)
                        if not last_run_failed:
                            code_dirty = False
                        output += output_notes(raw)
                if is_read:
                    # natijasiz qidiruvlar ketma-ket ko'paysa — to'xtashni aytamiz (suhbatda 12 ta bo'sh qidiruv bo'lgan)
                    empty_streak = empty_streak + 1 if EMPTY.match(raw.strip()) else 0
                    if empty_streak >= EMPTY_LIMIT:
                        output += STOP_SEARCH.format(n=empty_streak)
                else:
                    empty_streak = 0
                if ok and wants_desktop and spec is not None and spec.risk == "write":
                    where = _written_path(call.arguments, ctx.workspace)
                    if where is not None and not _inside(where, desktop_dir()):
                        # eval: "ish stolida yarat" desa ham model nisbiy yo'lga (ish papkasiga) yozardi
                        output += WRONG_PLACE.format(path=where, desktop=desktop_dir())
                if ok and wanted is not None:
                    got = WRITTEN_ROWS.search(raw)
                    if got and int(got.group(1)) != wanted:
                        # eval: "10 ta xodim" so'ralganda model 9 tasini yozib "10 ta" der edi
                        output += COUNT_MISMATCH.format(want=wanted, got=got.group(1))
                await emit(ToolEnd(call.id, call.name, ok, output, out_files))
                self.history.append({"role": "tool", "tool_name": call.name, "content": output})

        await emit(Error(
            f"{max_steps} qadam chegarasiga yetildi, vazifa tugallanmadi. "
            "Vazifani kichikroq qismlarga boʻlib qayta soʻrang."
        ))


def _unclosed(m: dict) -> bool:
    """Navbat yakuniy javobsiz qolganmi: oxirgi xabar asbob natijasi yoki asbob chaqiruvi."""
    return m.get("role") == "tool" or bool(m.get("role") == "assistant" and m.get("tool_calls"))
