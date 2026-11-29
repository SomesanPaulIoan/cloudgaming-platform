// A connected stream may still show GTA's pause menu. Require visual responses to
// deliberate camera input and reject a scene that changes during sham trials.
export async function qualifyGameplay(runTrial, resume, verifyMovement) {
  let checks;
  for (let attempt = 0; attempt < 2; attempt++) {
    if (attempt) await resume();
    checks = [];
    for (let index = 0; index < 4; index++) {
      checks.push(await runTrial({control: false, motion: index % 2 === 0 ? 165 : -165}));
      checks.push(await runTrial({control: true, motion: 0}));
    }
    if (checks.some(check => check.control && check.matched)) break;
    if (checks.filter(check => !check.control && check.dispatched && check.matched).length >= 3) {
      const movement = verifyMovement ? await verifyMovement() : undefined;
      return {qualified: !verifyMovement || (movement.dispatched && movement.matched), checks, movement};
    }
  }
  return {qualified: false, checks};
}
