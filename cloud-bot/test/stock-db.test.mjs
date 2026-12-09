import { test } from 'node:test';
import assert from 'node:assert';
import fs from 'node:fs';
import { toCsv, parseCsv, mergeFromCsv, COLUMNS, STOCK_FILE } from '../stock-db.mjs';

const STOCK = [
  '雷までの距離は、数を数えれば分かります\n\n光は一瞬で届きますが、"音"は遅れます',
  '鏡は左右を反転していません🐹\n\n上下はそのまま, 前後が反転',
  'アイスが柔らかいのは空気のおかげです\n\n朝礼で使うなら:\n「おはようございます」',
];

function addRow(csv, no, body) {
  return csv + `${no},,"${body.replace(/"/g, '""')}",,,,,フォーム,\n`;
}

test('toCsv → parseCsv で本文が1文字も変わらない（改行・カンマ・引用符を含む）', () => {
  const rows = parseCsv(toCsv(STOCK, 1));
  assert.deepStrictEqual(rows[0], COLUMNS);
  assert.deepStrictEqual(rows.slice(1).map(r => r[2]), STOCK);
  assert.deepStrictEqual(rows.slice(1).map(r => r[5]), ['投稿済', '未投稿', '未投稿']);
  assert.deepStrictEqual(rows.slice(1).map(r => r[4]), ['なし', 'なし', 'あり']);
});

test('実際の trivia-stock.json も往復で一致する', () => {
  const stock = JSON.parse(fs.readFileSync(STOCK_FILE, 'utf8'));
  const r = mergeFromCsv(stock, toCsv(stock, stock.length), stock.length);
  assert.deepStrictEqual(r.errors, []);
  assert.deepStrictEqual(r.stock, stock);
});

test('末尾追加は受け付ける（CRLF・末尾の空白は正規化）', () => {
  const csv = addRow(toCsv(STOCK, 1), 4, '新しい豆知識です\r\n\r\n本文  ');
  const r = mergeFromCsv(STOCK, csv, 1);
  assert.deepStrictEqual(r.errors, []);
  assert.deepStrictEqual(r.added, [4]);
  assert.strictEqual(r.stock[3], '新しい豆知識です\n\n本文');
  assert.deepStrictEqual(r.stock.slice(0, 3), STOCK);
});

test('未投稿分の修正は受け付け、投稿済みの修正は止める', () => {
  const editUnposted = toCsv(STOCK, 1).replace('上下はそのまま', '上下は変わらない');
  const ok = mergeFromCsv(STOCK, editUnposted, 1);
  assert.deepStrictEqual(ok.errors, []);
  assert.deepStrictEqual(ok.edited, [2]);

  const editPosted = toCsv(STOCK, 1).replace('光は一瞬で', '光はすぐ');
  const ng = mergeFromCsv(STOCK, editPosted, 1);
  assert.match(ng.errors[0], /No 1: 投稿済み/);
  assert.strictEqual(ng.stock, STOCK);
});

test('削除・並べ替え・空欄・重複・数式扱いの先頭文字はエラー', () => {
  const lines = toCsv(STOCK).trimEnd().split('\n');
  const header = lines[0];
  const deleted = mergeFromCsv(STOCK, `${header}\n${addRow('', 1, STOCK[0])}`);
  assert.ok(deleted.errors.some(e => /削除は不可/.test(e)));

  const swapped = mergeFromCsv(STOCK, addRow(addRow(addRow(header + '\n', 2, STOCK[1]), 1, STOCK[0]), 3, STOCK[2]));
  assert.ok(swapped.errors.some(e => /Noが/.test(e)));

  const base = toCsv(STOCK);
  assert.ok(mergeFromCsv(STOCK, addRow(base, 4, '')).errors.some(e => /空欄/.test(e)));
  assert.ok(mergeFromCsv(STOCK, addRow(base, 4, STOCK[1])).errors.some(e => /重複/.test(e)));
  assert.ok(mergeFromCsv(STOCK, addRow(base, 4, '=1+1')).errors.some(e => /数式/.test(e)));
});

test('No・本文の列が無いCSVは取り込まない', () => {
  const r = mergeFromCsv(STOCK, 'タイムスタンプ,記事本文\n2026/12/09,あ\n');
  assert.match(r.errors[0], /「No」「本文」/);
});
