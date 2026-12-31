// Ambient declarations for host modules the TUI provides at runtime.
// @opencode/plugin/tui is typed by the installed @opencode/plugin package.
/** An OpenTUI renderable. Voice builds nodes and hands them back; it never reads one. */
interface HostNode {
  readonly __hostNode: true;
}

declare module "@opentui/solid" {
  export function createElement(tag: string): HostNode;
  export function insert(parent: HostNode, child: unknown): void;
  export function setProp(node: HostNode, key: string, value: unknown): void;
}

declare module "solid-js" {
  export function createSignal<T>(initial: T): [() => T, (value: T | ((previous: T) => T)) => void];
}
