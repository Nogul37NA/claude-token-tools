// JSX runtime stand-in for CI: elements become plain objects; no test that renders runs in CI.
export const jsx = (type, props) => ({ type, props })
export const jsxs = jsx
export const jsxDEV = jsx
export const Fragment = 'Fragment'
