// Stands in for npm:@base44/sdk in tests. Each test sets globalThis.__base44.
export function createClientFromRequest(_req) {
  return globalThis.__base44;
}
export function createClient() {
  return globalThis.__base44;
}
