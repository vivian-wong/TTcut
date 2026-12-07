// One drawing routine for the score tally, used by the live preview overlay and by the
// frames burned into the exported file, so the two always look the same.

import type { ScoreBoard } from '../domain/score-timeline';

export function drawScoreboard(
  context: CanvasRenderingContext2D,
  width: number,
  height: number,
  board: ScoreBoard,
  names: readonly [string, string],
): void {
  context.clearRect(0, 0, width, height);
  const unit = height / 720;
  const row = Math.round(44 * unit);
  const pad = Math.round(14 * unit);
  const nameWidth = Math.round(220 * unit);
  const cell = Math.round(52 * unit);
  const panelWidth = pad + nameWidth + cell * 2 + pad;
  const panelHeight = row * 2 + pad * 2 + Math.round(22 * unit);
  const margin = Math.round(24 * unit);
  const left = Math.max(0, width - panelWidth - margin);
  const top = Math.max(0, height - panelHeight - margin);

  context.save();
  context.fillStyle = 'rgba(12, 16, 24, 0.78)';
  roundRect(context, left, top, panelWidth, panelHeight, 10 * unit);
  context.fill();

  context.textBaseline = 'middle';
  context.fillStyle = 'rgba(255, 255, 255, 0.7)';
  context.font = `600 ${Math.round(15 * unit)}px -apple-system, "Helvetica Neue", sans-serif`;
  context.fillText(`GAME ${board.game + 1}`, left + pad, top + pad + Math.round(8 * unit));
  context.textAlign = 'center';
  context.fillText('G', left + pad + nameWidth + cell / 2, top + pad + Math.round(8 * unit));
  context.fillText('P', left + pad + nameWidth + cell * 1.5, top + pad + Math.round(8 * unit));

  for (const player of [0, 1] as const) {
    const y = top + pad + Math.round(22 * unit) + row * player + row / 2;
    context.textAlign = 'left';
    context.fillStyle = '#ffffff';
    context.font = `600 ${Math.round(24 * unit)}px -apple-system, "Helvetica Neue", sans-serif`;
    const serving = board.serverIsA !== null && board.serverIsA === (player === 0);
    const name = names[player] || (player === 0 ? 'A' : 'B');
    context.fillText(fit(context, name, nameWidth - Math.round(26 * unit)), left + pad + Math.round(22 * unit), y);
    if (serving) {
      context.fillStyle = '#ffd33d';
      context.beginPath();
      context.arc(left + pad + Math.round(8 * unit), y, Math.round(6 * unit), 0, Math.PI * 2);
      context.fill();
    }
    context.textAlign = 'center';
    context.fillStyle = 'rgba(255, 255, 255, 0.75)';
    context.font = `600 ${Math.round(24 * unit)}px -apple-system, "Helvetica Neue", sans-serif`;
    context.fillText(String(board.games[player]), left + pad + nameWidth + cell / 2, y);
    context.fillStyle = '#ffffff';
    context.font = `700 ${Math.round(28 * unit)}px -apple-system, "Helvetica Neue", sans-serif`;
    context.fillText(String(board.score[player]), left + pad + nameWidth + cell * 1.5, y);
  }
  context.restore();
}

function fit(context: CanvasRenderingContext2D, text: string, width: number): string {
  if (context.measureText(text).width <= width) return text;
  let cut = text;
  while (cut.length > 1 && context.measureText(`${cut}…`).width > width) cut = cut.slice(0, -1);
  return `${cut}…`;
}

function roundRect(context: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  context.beginPath();
  context.moveTo(x + r, y);
  context.arcTo(x + w, y, x + w, y + h, r);
  context.arcTo(x + w, y + h, x, y + h, r);
  context.arcTo(x, y + h, x, y, r);
  context.arcTo(x, y, x + w, y, r);
  context.closePath();
}

/** One transparent full-frame PNG per scoreboard state, for burning into the export. */
export function renderScoreFrames(
  spans: readonly { start: number; end: number; board: ScoreBoard }[],
  names: readonly [string, string],
  width: number,
  height: number,
): { start: number; end: number; png: string }[] {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d');
  if (!context) return [];
  return spans.map((span) => {
    drawScoreboard(context, width, height, span.board, names);
    return { start: span.start, end: span.end, png: canvas.toDataURL('image/png').replace(/^data:image\/png;base64,/, '') };
  });
}
