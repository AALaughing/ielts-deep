import assert from "node:assert/strict";
import {
  clearPageController,
  isRouteCurrent,
  leaveCurrentPage,
  nextRouteSeq,
  registerPageController,
  state,
} from "../static/js/ui.js";

// 1. Same route path stays without prompting or destroying
{
  let leaveCalls = 0;
  let destroyCalls = 0;
  registerPageController({
    id: "exam",
    matchPath: (p) => p === "/exam/42",
    restoreHash: "#/exam/42",
    beforeLeave: async () => {
      leaveCalls += 1;
      return true;
    },
    destroy: () => {
      destroyCalls += 1;
    },
  });
  const res = await leaveCurrentPage("/exam/42");
  assert.equal(res.stay, true);
  assert.equal(leaveCalls, 0);
  assert.equal(destroyCalls, 0);
  assert.equal(state.activePage?.id, "exam");
  clearPageController(state.activePage);
}

// 2. Cancelling beforeLeave preserves active controller, restores hash, and calls destroy 0 times
{
  let destroyCalls = 0;
  let restoredTo = null;
  registerPageController({
    id: "exam",
    matchPath: (p) => p === "/exam/7",
    restoreHash: "#/exam/7",
    beforeLeave: async () => false,
    destroy: () => {
      destroyCalls += 1;
    },
  });
  const res = await leaveCurrentPage("/history", (h) => {
    restoredTo = h;
  });
  assert.equal(res.cancelled, true);
  assert.equal(restoredTo, "#/exam/7");
  assert.equal(destroyCalls, 0);
  assert.equal(state.activePage?.id, "exam");
}

// 3. Confirming beforeLeave invokes idempotent destroy AT MOST ONCE even across extra calls
{
  let destroyCalls = 0;
  const ctrl = registerPageController({
    id: "exam",
    matchPath: (p) => p === "/exam/7",
    restoreHash: "#/exam/7",
    beforeLeave: async () => true,
    destroy: () => {
      destroyCalls += 1;
    },
  });
  const res = await leaveCurrentPage("/history");
  assert.equal(res.cancelled, false);
  assert.equal(res.stay, false);
  assert.equal(destroyCalls, 1);
  assert.equal(state.activePage, null);
  await ctrl.destroy();
  assert.equal(destroyCalls, 1);
}

// 4. Repeated 3 enter/exit cycles keep active resource/timer counts cleanly balanced & sequence guards discard stale mounts
{
  let activeListeners = 0;
  let activeTimers = 0;
  for (let i = 0; i < 3; i += 1) {
    activeListeners += 1;
    activeTimers += 1;
    registerPageController({
      id: `cycle-${i}`,
      destroy: () => {
        activeListeners -= 1;
        activeTimers -= 1;
      },
    });
    const res = await leaveCurrentPage("/next");
    assert.equal(res.cancelled, false);
    assert.equal(activeListeners, 0);
    assert.equal(activeTimers, 0);
  }

  const seq1 = nextRouteSeq();
  const seq2 = nextRouteSeq();
  assert.equal(isRouteCurrent(seq1), false);
  assert.equal(isRouteCurrent(seq2), true);
}

// 5. Strict object-identity clearPageController & superseded leaveCurrentPage (R04)
{
  const ctrl1 = registerPageController({ id: "speaking-practice" });
  const ctrl2 = registerPageController({ id: "speaking-practice" });
  clearPageController(ctrl1);
  assert.equal(state.activePage, ctrl2);
  clearPageController(ctrl2);
  assert.equal(state.activePage, null);

  let releaseA;
  let bDestroyCalls = 0;
  registerPageController({
    id: "page-a",
    beforeLeave: () => new Promise((resolve) => {
      releaseA = resolve;
    }),
  });
  const pendingLeave = leaveCurrentPage("/next");
  const ctrlB = registerPageController({
    id: "page-b",
    destroy: () => {
      bDestroyCalls += 1;
    },
  });
  releaseA(true);
  const res = await pendingLeave;
  assert.equal(res.cancelled, true);
  assert.equal(state.activePage, ctrlB);
  assert.equal(bDestroyCalls, 0);
  clearPageController(ctrlB);
}

console.log("Router lifecycle & idempotent cleanup tests passed.");
