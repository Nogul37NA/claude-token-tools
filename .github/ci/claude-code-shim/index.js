// Stand-in for the engine module `claude-code`, for CI only: enough for hooks/register.tsx to load so the
// pure helpers it exports can be tested. Nothing here behaves like the engine.
export const atom = (value) => ({ value })
export const read = (box) => box?.value
export const update = () => {}
