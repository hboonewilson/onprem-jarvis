/** The core's reducer, which only tests import (`web/core/state.js`). */
declare module "jarvis-core-state" {
  export function initialState(): object;
  export function reduce(state: object, action: object): object;
}
