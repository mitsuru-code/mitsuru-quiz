/**
 * 豆知識DB（Googleスプレッドシート）用 Apps Script
 *
 * 貼り付け先: スプレッドシート「豆知識DB」→ 拡張機能 → Apps Script → このファイルの中身を全部貼って保存
 * 初回だけ: スプレッドシートを再読み込み → メニュー「豆知識DB」→「① 初期設定（フォーム作成）」
 *
 * できること:
 *   - スマホ用の入力フォーム「豆知識を追加」を作り、回答を「ストック」シートの末尾に自動で1行追加する
 *   - 見出し・文字数・朝礼台本の有無を自動で埋める
 *
 * 「ストック」シートは cloud-bot/stock-db.mjs が読むので、次の3つは守ってください:
 *   - 「ストック」シートを一番左に置く（CSV書き出しは先頭シートが対象）
 *   - 列の順番を変えない: No / 見出し / 本文 / 文字数 / 朝礼台本 / 状態 / ジャンル / 登録元 / 登録日
 *   - 行を削除・並べ替えしない（投稿済みの記事を変えると投稿順がずれる。未投稿分の本文修正はOK）
 */

var SHEET_NAME = 'ストック';
var COLUMNS = ['No', '見出し', '本文', '文字数', '朝礼台本', '状態', 'ジャンル', '登録元', '登録日'];
var GENRES = ['科学', '言葉', '食べ物', '生き物', '暮らし', '仕事', '歴史', 'その他'];
var FORM_TITLE = '豆知識を追加';
var Q_BODY = '記事本文';
var Q_GENRE = 'ジャンル';

function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu('豆知識DB')
    .addItem('① 初期設定（フォーム作成）', 'setup')
    .addItem('フォームのURLを表示', 'showFormUrl')
    .addItem('見出し・文字数を再計算', 'recalcAll')
    .addToUi();
}

function stockSheet_() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) {
    // CSVから変換した直後はシート名がファイル名などになっているので、先頭シートを改名する
    sheet = ss.getSheets()[0];
    sheet.setName(SHEET_NAME);
  }
  return sheet;
}

function moveStockToFront_() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  ss.setActiveSheet(stockSheet_());
  ss.moveActiveSheet(1);
}

function setup() {
  var ui = SpreadsheetApp.getUi();
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sheet = stockSheet_();

  var header = sheet.getRange(1, 1, 1, COLUMNS.length).getValues()[0];
  if (header.join() !== COLUMNS.join()) {
    ui.alert('「ストック」シートの1行目が想定と違います:\n' + header.join(' / ') +
      '\n\n想定: ' + COLUMNS.join(' / '));
    return;
  }

  // 見た目: 1行目固定・本文は折り返し・本文列は書式なしテキスト（先頭の「=」を数式にしない）
  sheet.setFrozenRows(1);
  sheet.setFrozenColumns(2);
  sheet.setColumnWidth(2, 260);
  sheet.setColumnWidth(3, 420);
  sheet.getRange('C:C').setNumberFormat('@').setWrap(true).setVerticalAlignment('top');
  sheet.getRange(1, 1, 1, COLUMNS.length).setFontWeight('bold').setBackground('#fde9c9');

  var props = PropertiesService.getDocumentProperties();
  var form;
  var formId = props.getProperty('FORM_ID');
  if (formId) {
    try { form = FormApp.openById(formId); } catch (e) { form = null; }
  }
  if (!form) {
    form = FormApp.create(FORM_TITLE)
      .setDescription('Xに投稿する豆知識記事を1本ずつ追加します。1行目が見出しになります。')
      .setCollectEmail(false)
      .setProgressBar(false);
    form.addParagraphTextItem()
      .setTitle(Q_BODY)
      .setHelpText('そのまま投稿される本文。1行目＝見出し、空行のあとに本文、最後に「朝礼で使うなら:」があれば朝礼台本として扱います。')
      .setRequired(true);
    form.addListItem().setTitle(Q_GENRE).setChoiceValues(GENRES).setRequired(false);
    form.setDestination(FormApp.DestinationType.SPREADSHEET, ss.getId());
    props.setProperty('FORM_ID', form.getId());
    SpreadsheetApp.flush();
  }
  moveStockToFront_();

  // 送信トリガーは二重登録すると1回の送信で2行入るので、付け直す
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'onFormSubmitHandler') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('onFormSubmitHandler').forSpreadsheet(ss).onFormSubmit().create();

  recalcAll();
  showFormUrl();
}

function showFormUrl() {
  var formId = PropertiesService.getDocumentProperties().getProperty('FORM_ID');
  if (!formId) {
    SpreadsheetApp.getUi().alert('まだフォームがありません。「① 初期設定」を実行してください。');
    return;
  }
  var url = FormApp.openById(formId).getPublishedUrl();
  SpreadsheetApp.getUi().alert('入力フォームのURL（スマホのホーム画面に追加すると便利です）:\n\n' + url);
}

function normalize_(text) {
  return String(text || '').replace(/\r\n?/g, '\n').replace(/\s+$/, '');
}

function derived_(body) {
  return {
    headline: body.split('\n')[0].trim(),
    length: Array.from(body).length,
    chorei: body.indexOf('朝礼で使うなら') >= 0 ? 'あり' : 'なし'
  };
}

function onFormSubmitHandler(e) {
  var body = normalize_((e.namedValues[Q_BODY] || [''])[0]);
  if (!body) return;
  var genre = ((e.namedValues[Q_GENRE] || [''])[0] || '').trim();

  var lock = LockService.getDocumentLock();
  lock.waitLock(30000);
  try {
    var sheet = stockSheet_();
    var lastRow = sheet.getLastRow();
    var no = lastRow < 2 ? 1 : Number(sheet.getRange(lastRow, 1).getValue()) + 1;
    var d = derived_(body);
    var row = lastRow + 1;
    sheet.getRange(row, 3).setNumberFormat('@');
    sheet.getRange(row, 1, 1, COLUMNS.length).setValues([[
      no, d.headline, body, d.length, d.chorei, '未投稿', genre, 'フォーム', new Date()
    ]]);
  } finally {
    lock.releaseLock();
  }
}

// 本文をシート上で直接直したときに、見出し・文字数・朝礼台本の列を本文に合わせ直す
function recalcAll() {
  var sheet = stockSheet_();
  var n = sheet.getLastRow() - 1;
  if (n < 1) return;
  var bodies = sheet.getRange(2, 3, n, 1).getValues();
  var out = bodies.map(function (r) {
    var d = derived_(normalize_(r[0]));
    return [d.headline, r[0], d.length, d.chorei];
  });
  sheet.getRange(2, 2, n, 1).setValues(out.map(function (r) { return [r[0]]; }));
  sheet.getRange(2, 4, n, 2).setValues(out.map(function (r) { return [r[2], r[3]]; }));
}
