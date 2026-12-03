"""Per-model serving state, declared once and derived in one place.

A backend's process being alive says nothing about whether it answers: a
llama-server reading several GB of weights, one that crashed during load and
one that hung are all "alive or not" without being ready. This module names
the states a reader needs and derives them from one set of observations, so
the Models tab, the audio health route and the on-demand loader cannot
disagree about a model. ``docs/serving-state.md`` has the state table.

States:

* ``stopped`` — no process of ours, nothing on the port.
* ``loading`` — ours, spawned (or inherited) and not yet answering, still
  inside the load deadline.
* ``ready`` — ours and answering.
* ``adopted`` — someone else's process holds the port, confirmed to be this
  engine's binary running this row's command (the hub routes to it but did not
  start it).
* ``mismatched`` — an engine binary the hub did not spawn (inherited, or on the
  port) runs a different command line than the row launches now.
* ``failed`` — ours died on its own, never answered within the deadline, or
  stopped answering after it was ready; ``reason`` says which.
* ``unknown`` — a fact needed to tell the states apart could not be gathered
  (the listening-port snapshot, the readiness probe, the port holder's
  identity or its command line), the port holder is not this engine's binary,
  or the facts contradict each other.

:func:`derive` is pure: it reads one frozen :class:`Observation` and returns
a :class:`Serving`. ``backend_process.serving`` gathers the observation and
latches the launch record's ``ready`` flag, so the only mutation lives with
the code that owns the process handles.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from .server_process import OWNERSHIP_EXTERNAL, OWNERSHIP_NONE, OWNERSHIP_OURS

# How long a spawned backend may take to answer before it reads as failed.
# Sized for the heaviest row (a multi-GB GGUF read from disk); it is also the
# budget the on-demand first request waits (``on_demand.READY_DEADLINE_S``).
LOAD_DEADLINE_S = 180.0

class ServingState(str, Enum):
    """What a model is doing right now. Values travel as ``state``."""

    STOPPED = "stopped"
    LOADING = "loading"
    READY = "ready"
    ADOPTED = "adopted"
    MISMATCHED = "mismatched"
    FAILED = "failed"
    UNKNOWN = "unknown"


# States in which the model serves requests: what "running" means to a reader.
SERVING = frozenset({ServingState.READY, ServingState.ADOPTED})


@dataclass
class LaunchRecord:
    """One spawn (or inheritance) of a backend the hub owns.

    ``spawned_at`` is ``time.monotonic()`` at spawn. ``ready`` latches the
    first time the live process answers, so a later loss of the probe reads
    as "stopped answering" rather than "still loading". A deliberate stop
    drops the record, which is what tells "stopped" from "died on its own".
    """

    spawned_at: float
    ready: bool = False


@dataclass(frozen=True)
class Observation:
    """What a reader saw for one model at one moment.

    ``probe`` is ``None`` when the readiness probe could not be run;
    ``port_held`` is ``None`` when the listening-port snapshot failed;
    ``holder_confirmed`` is ``None`` when the holder's identity could not be
    read; and ``command_matches`` is ``None`` when the process's command line
    could not be read. Each is unknown, never a negative.
    """

    alive: bool                         # our Popen, or an adopted PID whose identity still matches
    exit_code: Optional[int]            # our Popen's exit code once it died
    launched: bool                      # a launch record exists (the hub never stopped it)
    was_ready: bool                     # that launch answered a probe at least once
    load_age_s: Optional[float]         # seconds since that launch
    probe: Optional[bool]               # the backend answered its probe; None = not run
    port_held: Optional[bool]           # someone listens on the port; None = snapshot failed
    pid: Optional[int] = None           # ours while alive, else the port holder's
    # The port holder is this engine's binary: True confirmed, False another
    # program, None could not be established. Unset is unconfirmed, so a
    # reader that skips the check cannot produce ``adopted``.
    holder_confirmed: Optional[bool] = None
    # The process (ours, or the confirmed holder) runs the row's launch command.
    # Unset is unconfirmed, so it cannot produce ``ready`` or ``adopted``.
    command_matches: Optional[bool] = None


@dataclass(frozen=True)
class Serving:
    """A derived state plus the reason a ``failed`` / ``unknown`` state carries.

    ``ownership`` and ``pid`` are the older tri-state fields, derived here so
    no reader computes them on its own. An ``unknown`` state keeps ownership
    ``none``, the value older clients already read; ``state`` is what tells it
    apart from a confirmed stop.
    """

    state: ServingState
    reason: Optional[str] = None
    ownership: str = OWNERSHIP_NONE
    pid: Optional[int] = None


def _exited(exit_code: Optional[int], was_ready: bool) -> str:
    when = "after it was ready" if was_ready else "during load"
    code = f" (exit code {exit_code})" if exit_code is not None else ""
    return f"process exited {when}{code}"


def _derive_alive(obs: Observation, deadline_s: float) -> Serving:
    ours = {"ownership": OWNERSHIP_OURS, "pid": obs.pid}
    if obs.command_matches is None:
        return Serving(
            ServingState.UNKNOWN,
            "server's command line could not be read; not confirmed as this row's", **ours,
        )
    if not obs.command_matches:
        return Serving(
            ServingState.MISMATCHED,
            "running a different command line than this row's: Stop, then Start", **ours,
        )
    if obs.probe is None:
        return Serving(ServingState.UNKNOWN, "readiness probe could not be run", **ours)
    if obs.probe:
        return Serving(ServingState.READY, **ours)
    if not obs.launched:
        return Serving(ServingState.UNKNOWN, "process is alive but has no launch record", **ours)
    if obs.was_ready:
        return Serving(ServingState.FAILED, "process is alive but stopped answering", **ours)
    if obs.load_age_s is not None and obs.load_age_s > deadline_s:
        return Serving(
            ServingState.FAILED,
            f"did not answer within {deadline_s:.0f}s of starting", **ours,
        )
    return Serving(ServingState.LOADING, **ours)


def _derive_foreign_holder(obs: Observation) -> Serving:
    """Someone else holds the port: ``adopted`` only once it is confirmed to be this row's backend."""
    if obs.holder_confirmed:
        if obs.command_matches is None:
            return Serving(ServingState.UNKNOWN, "port holder's command line could not be read")
        external = {"ownership": OWNERSHIP_EXTERNAL, "pid": obs.pid}
        if not obs.command_matches:
            return Serving(
                ServingState.MISMATCHED,
                "port holder runs a different command line than this row's: Force stop, then Start",
                **external,
            )
        return Serving(ServingState.ADOPTED, **external)
    if obs.holder_confirmed is False:
        return Serving(ServingState.UNKNOWN, "port holder is not this model's server binary")
    return Serving(ServingState.UNKNOWN, "port holder's identity could not be confirmed")


def derive(obs: Observation, deadline_s: float = LOAD_DEADLINE_S) -> Serving:
    """The one derivation of a model's serving state from what a reader saw."""
    if obs.alive:
        return _derive_alive(obs, deadline_s)
    if obs.port_held:
        return _derive_foreign_holder(obs)
    # Not alive, but the hub never stopped it: it died on its own.
    if obs.launched:
        return Serving(ServingState.FAILED, _exited(obs.exit_code, obs.was_ready))
    if obs.port_held is None:
        # No holder to identify, so even an answering listener is unconfirmed.
        return Serving(ServingState.UNKNOWN, "listening-port snapshot failed")
    if obs.probe:
        return Serving(ServingState.UNKNOWN, "answers its probe but no process holds the port")
    return Serving(ServingState.STOPPED)
