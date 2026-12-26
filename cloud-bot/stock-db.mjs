// 豆知識ストック（cloud-bot/trivia-stock.json）と Googleスプレッドシート「豆知識DB」の橋渡し。
//
//   スプレッドシート = 閲覧・検索・追加・下書き修正の場（スマホのフォームから追加できる）
//   trivia-stock.json = Botが読む正本（配列の添字で投稿位置を管理している）
//
// 使い方:
//   node cloud-bot/stock-db.mjs export > stock.csv          JSON → CSV（スプレッドシートの初期データ）
//   node cloud-bot/stock-db.mjs import stock.csv            CSV → JSON の差分確認だけ（書き込まない）
//   node cloud-bot/stock-db.mjs import stock.csv --write    確認して問題なければ trivia-stock.json に反映
//
// 取り込みは「末尾追加」と「未投稿分の修正」だけを受け付ける。投稿済み記事の変更・削除・並べ替えは
// post-quiz.mjs の detectStockShift() が警告する事故（投稿順のずれ）につながるため、エラーで止める。
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const STOCK_FILE = path.join(__dirname, 'trivia-stock.json');
export const STATE_FILE = path.join(__dirname, 'state.json');

// スプレッドシート「ストック」シートの列。順番を変えるとApps Script側（cloud-bot/sheets/Code.gs）もずれる
export const COLUMNS = ['No', '見出し', '本文', '文字数', '朝礼台本', '状態', 'ジャンル', '登録元', '登録日'];

// Sheetsは「=」「+」「-」「@」で始まるセルを数式として読み込んでしまう
const FORMULA_LEAD = /^[=+\-@]/;

export function headline(article) {
  return String(article).split('\n')[0].trim();
}

export function normalize(text) {
  return String(text ?? '').replace(/\r\n?/g, '\n').replace(/\s+$/, '');
}

function csvCell(value) {
  const s = String(value ?? '');
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function toCsv(stock, nextIndex = 0) {
  const lines = [COLUMNS.join(',')];
  stock.forEach((article, i) => {
    lines.push([
      i + 1,
      headline(article),
      article,
      [...article].length,
      article.includes('朝礼で使うなら') ? 'あり' : 'なし',
      i < nextIndex ? '投稿済' : '未投稿',
      '',
      '既存JSON',
      '',
    ].map(csvCell).join(','));
  });
  return lines.join('\n') + '\n';
}

// RFC4180のCSVを行の配列に。セル内の改行・""エスケープに対応する（依存ライブラリなし）
export function parseCsv(text) {
  const src = String(text).replace(/^﻿/, '');
  const rows = [];
  let row = [];
  let cell = '';
  let quoted = false;
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (quoted) {
      if (c === '"') {
        if (src[i + 1] === '"') { cell += '"'; i++; } else { quoted = false; }
      } else {
        cell += c;
      }
    } else if (c === '"') {
      quoted = true;
    } else if (c === ',') {
      row.push(cell); cell = '';
    } else if (c === '\n' || c === '\r') {
      if (c === '\r' && src[i + 1] === '\n') i++;
      row.push(cell); rows.push(row); row = []; cell = '';
    } else {
      cell += c;
    }
  }
  if (cell !== '' || row.length) { row.push(cell); rows.push(row); }
  return rows.filter(r => r.some(v => v.trim() !== ''));
}

// CSVの行と現在のストックを突き合わせ、反映後の配列と報告を返す。errorsが1件でもあれば反映しない
export function mergeFromCsv(stock, csvText, nextIndex = 0) {
  const errors = [];
  const added = [];
  const edited = [];
  const rows = parseCsv(csvText);
  if (!rows.length) return { stock, added, edited, errors: ['CSVが空です'] };

  const header = rows[0].map(h => h.trim());
  const noCol = header.indexOf('No');
  const bodyCol = header.indexOf('本文');
  if (noCol < 0 || bodyCol < 0) {
    return { stock, added, edited, errors: ['見出し行に「No」「本文」の列がありません（「ストック」シートを書き出してください）'] };
  }

  const bodies = rows.slice(1).map((r, k) => {
    const no = Number((r[noCol] || '').trim());
    if (no !== k + 1) errors.push(`${k + 2}行目: Noが ${r[noCol] || '空欄'} です（${k + 1} であるべき。並べ替え・行削除は不可）`);
    const body = normalize(r[bodyCol]);
    if (!body) errors.push(`No ${k + 1}: 本文が空欄です`);
    else if (FORMULA_LEAD.test(body)) errors.push(`No ${k + 1}: 本文が「${body[0]}」で始まっています（Sheetsが数式扱いするため不可）`);
    return body;
  });

  if (bodies.length < stock.length) {
    errors.push(`シートの記事数(${bodies.length})が現在のストック(${stock.length})より少ないです。削除は不可です`);
  }

  const seen = new Map();
  bodies.forEach((body, i) => {
    if (!body) return;
    if (seen.has(body)) errors.push(`No ${i + 1}: No ${seen.get(body) + 1} と本文が重複しています`);
    else seen.set(body, i);
  });

  const next = stock.slice();
  bodies.forEach((body, i) => {
    if (!body) return;
    if (i < stock.length) {
      if (body === normalize(stock[i])) return;
      if (i < nextIndex) {
        errors.push(`No ${i + 1}: 投稿済みの記事が変更されています（投稿順がずれるため不可。シートを元に戻してください）`);
      } else {
        next[i] = body;
        edited.push(i + 1);
      }
    } else {
      next.push(body);
      added.push(i + 1);
    }
  });

  return errors.length ? { stock, added: [], edited: [], errors } : { stock: next, added, edited, errors };
}

function readNextIndex(statePath = STATE_FILE) {
  try {
    return Number(JSON.parse(fs.readFileSync(statePath, 'utf8')).triviaNextIndex) || 0;
  } catch {
    return 0;
  }
}

function main(argv) {
  const [cmd, file, ...flags] = argv;
  const stock = JSON.parse(fs.readFileSync(STOCK_FILE, 'utf8'));
  const nextIndex = readNextIndex();

  if (cmd === 'export') {
    process.stdout.write(toCsv(stock, nextIndex));
    return 0;
  }
  if (cmd === 'import' && file) {
    const result = mergeFromCsv(stock, fs.readFileSync(file, 'utf8'), nextIndex);
    if (result.errors.length) {
      console.error(`❌ 取り込みを中止しました（${result.errors.length}件）`);
      result.errors.forEach(e => console.error('  - ' + e));
      return 1;
    }
    console.log(`現在 ${stock.length}件 → 反映後 ${result.stock.length}件（投稿済み ${nextIndex}件は変更なしを確認）`);
    console.log(`  追加: ${result.added.length}件 ${result.added.length ? 'No ' + result.added.join(', ') : ''}`);
    console.log(`  未投稿分の修正: ${result.edited.length}件 ${result.edited.length ? 'No ' + result.edited.join(', ') : ''}`);
    result.added.concat(result.edited).forEach(no => console.log(`  [No ${no}] ${headline(result.stock[no - 1])}`));
    if (!flags.includes('--write')) {
      console.log('（確認のみ。反映するには --write を付けて再実行）');
      return 0;
    }
    if (!result.added.length && !result.edited.length) {
      console.log('変更はありません');
      return 0;
    }
    fs.writeFileSync(STOCK_FILE, JSON.stringify(result.stock, null, 2) + '\n');
    console.log('✅ trivia-stock.json に反映しました');
    return 0;
  }
  console.error('使い方: node cloud-bot/stock-db.mjs export | import <csv> [--write]');
  return 2;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exit(main(process.argv.slice(2)));
}
