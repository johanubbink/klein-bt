export const meta = {
  name: 'klein-step',
  description: 'One klein change: the implementer builds the plan test-first, then the reviewer gates it with the full suite',
  whenToUse: 'An approved plan for one change on a branch. args: {plan, branch, base?, purpose?}',
  phases: [
    { title: 'Implement', detail: 'the implementer agent, test-first, commits on the branch' },
    { title: 'Review', detail: 'the reviewer agent: lint and complexity gate, diff review, one full suite' },
  ],
}

// args: plan (the full plan with its acceptance criteria), branch (checked
// out already), base (what the branch is diffed against, default main) and
// purpose (one line on what the change is for, default: the plan's first line).
const { plan, branch, base = 'main', purpose } = args ?? {}
if (!plan || !branch) throw new Error('klein-step needs args {plan, branch}')
const why = purpose ?? plan.trim().split('\n')[0]

// Both agents work in the one working tree, one after the other: the machine
// can't take two test runs at once. Neither pushes; the caller does.
const rules = `Branch \`${branch}\` (checked out), base \`${base}\`: diff and run \`scripts/check.py --diff ${base}\` against it. Commit on the branch; do not push and do not open a PR.`

phase('Implement')
const built = await agent(
  `Implement this approved plan.\n\n${rules}\n\n## Plan\n\n${plan}\n\n` +
  'Report what you built, every call you made where the plan was wrong or incomplete, ' +
  'the commands you ran with their results (a failure verbatim), and what you left for the reviewer.',
  { agentType: 'implementer', label: 'implement', phase: 'Implement' })
if (!built) throw new Error('the implementer did not finish; nothing was reviewed')

phase('Review')
const reviewed = await agent(
  `Review and clean up the change on this branch.\n\n${rules}\n\nWhat it is for: ${why}\n\n` +
  `## The plan it implements\n\n${plan}\n\n## The implementer's report (check it, don't trust it)\n\n${built}\n\n` +
  'Report what you found, what you changed, and the full-suite result with its counts (a failure verbatim).',
  { agentType: 'reviewer', label: 'review', phase: 'Review' })

return { implementer: built, reviewer: reviewed ?? 'the reviewer did not finish: the branch is unreviewed' }
