"""How the chat goes on after a restart of phlo that cut its answer off.

Much of what the chat does restarts the API, which is where its own answer is worked on.
The page then has a new answer go on from the one that was cut off. That one kept what it
looked up and did, so the model hears how each of those things ended, and what the person
approved is not done a second time.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from uuid import NAMESPACE_OID, uuid5

from phlo.asks import Ask

from phlo_api.assistant.asking import may_be_repeated
from phlo_api.assistant.lookups import LookupRefused
from phlo_api.assistant.outcomes import in_words, outcome_of

if TYPE_CHECKING:
    from phlo_api.assistant.acting import Acting

#: Where a question keeps what the answer that it goes on from had done.
GIVEN = "restarted"
WORDS = "phlo started again, and Flo goes on"
_WAITS = 600.0
_LOOKS_EVERY = 1.0
_LONGEST_SAID = 4000


def id_after(cut: str) -> str:
    """The id of the answer that goes on from one, so that there is only ever one."""
    return uuid5(NAMESPACE_OID, cut).hex


def question_after(cut: Ask) -> dict[str, Any]:
    """The same question again, with what its answer had come to."""
    result = cut.result or {}
    before = cut.given.get(GIVEN) or {"shown": [], "looked": [], "did": []}
    offers = result.get("offers") or []
    looked = [step["text"] for step in result.get("steps") or [] if step["kind"] != "offer"]
    return {
        **cut.given,
        GIVEN: {
            "ask": cut.id,
            "said": cut.said[-_LONGEST_SAID:],
            "shown": list(dict.fromkeys(before["shown"] + cut.shown)),
            "looked": before["looked"] + looked,
            "did": before["did"] + [offer for offer in offers if _is_decided(offer)],
            # Nobody could press these yet, because the answer was not there.
            "left": [
                offer for offer in offers if not _is_decided(offer) and not offer.get("dismissed")
            ],
        },
    }


def all_offers(ask: Ask) -> list[dict[str, Any]]:
    """What an answer offered, with what the answers did that it went on from."""
    return [
        *(ask.given.get(GIVEN) or {}).get("did", []),
        *((ask.result or {}).get("offers") or []),
    ]


async def how_far_it_got(acting: Acting, restarted: Mapping[str, Any]) -> str:
    """What the model hears about the answer that was cut off, once what it began is over."""
    asking = acting.asking
    # What it saw of the web and of data still decides what it may do without a person.
    asking.show(*restarted["shown"])
    await asking.doing("phlo is back. Looking at how far it got")
    did = [f"- {in_words(offer)}: {await _went(acting, offer)}" for offer in restarted["did"]]
    left = []
    for offer in restarted["left"]:
        try:
            went = await acting.carry_over(offer)
        except LookupRefused as exc:
            went = str(exc)
        left.append(f"- {in_words(offer)}" + (f": {went}" if went else ""))
    # The restart can be there because someone turned one of the settings off.
    known = may_be_repeated(restarted["shown"], asking.assistant.settings) is not None
    looked, said = restarted["looked"], restarted["said"] if known else ""
    parts = [
        "(phlo started again while you were answering this, probably because of something that "
        "you did, and is back now. The page told the person, so do not explain it.",
        "You had looked up: " + "; ".join(looked) + "." if looked else "",
        f"You had written: {said}" if said else "",
        "\n".join(["This is what you did, and how it went:", *did]) if did else "",
        "\n".join(["You also offered this, and it still stands:", *left]) if left else "",
        "Do nothing of that again. Go on where you were, and look something up again only when "
        "you need it.)",
    ]
    return "\n\n".join(part for part in parts if part)


async def _went(acting: Acting, offer: dict[str, Any]) -> str:
    asking = acting.asking
    try:
        if offer["kind"] == "request":
            return await acting.after_restart(offer)
    except LookupRefused as exc:
        return str(exc)
    if offer["kind"] == "web":
        return "The person had you look it up."
    until = asyncio.get_running_loop().time() + _WAITS
    while (went := await outcome_of(offer, asking.assistant.settings)) is None:
        if "asked" in {offer["change"], offer["job"]}:
            return "phlo stopped while it did this. Look whether it was done."
        if asyncio.get_running_loop().time() > until:
            return "It still runs."
        await asking.doing(in_words(offer))
        await asyncio.sleep(_LOOKS_EVERY)
    _, said, seen = went
    asking.show(*seen)
    return said or "done"


def _is_decided(offer: Mapping[str, Any]) -> bool:
    return bool(
        offer.get("request") or offer.get("change") or offer.get("job") or offer.get("done")
    )


__all__ = ["GIVEN", "WORDS", "all_offers", "how_far_it_got", "id_after", "question_after"]
