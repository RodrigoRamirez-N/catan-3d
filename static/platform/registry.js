/**
 * Frontend game adapter registry with dynamic ES module loading.
 */
export const FRONTEND_GAMES = {
  catan: () => import('/static/games/catan/adapter.js'),
  connect4: () => import('/static/games/connect4/adapter.js'),
};

export async function loadGameAdapter(gameId) {
  const loader =
    FRONTEND_GAMES[gameId] ||
    (() => import(`/static/games/${encodeURIComponent(gameId)}/adapter.js`));

  let mod;
  try {
    mod = await loader();
  } catch {
    throw new Error(`El adaptador del juego "${gameId}" aún no está disponible.`);
  }

  if (!mod || typeof mod.createGameAdapter !== 'function') {
    throw new Error(`El módulo de "${gameId}" no exporta createGameAdapter().`);
  }

  return mod.createGameAdapter();
}
