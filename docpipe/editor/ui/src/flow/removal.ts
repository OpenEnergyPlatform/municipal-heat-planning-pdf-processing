/* How many steps a step holds inside itself: a loop, round, branching or "side by side" with what stands in it, at any
   depth; a step alone holds none. Deleting a step that holds others asks first. No import that runs and no words of the
   page, so node can run it in a test. */
type Obj = Record<string, any>;

export function holdsSteps(n: Obj): number {
  const lists: Obj[][] = [];
  if (Array.isArray(n.steps)) lists.push(n.steps);
  if (Array.isArray(n.else)) lists.push(n.else);
  for (const w of [...(Array.isArray(n.if) ? n.if : []), ...(Array.isArray(n.together) ? n.together : [])]) {
    if (w && Array.isArray(w.steps)) lists.push(w.steps);
  }
  let count = 0;
  for (const steps of lists) for (const s of steps) count += 1 + holdsSteps(s);
  return count;
}
