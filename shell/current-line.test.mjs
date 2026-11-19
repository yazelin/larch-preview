import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  bridgeCustomDialogue, customDialogueMessage, CUSTOM_DIALOGUE_MESSAGE,
  locateCurrent, prioritizeMatches,
} from './current-line.js';
import { locate } from './match.js';

const project = {
  boards: [{
    id: 'main',
    nodes: [
      { id: 'start', data: { type: 'dialogue', start: true, dialogueLines: [
        { speaker: '旁白', text: '開場。' }, { speaker: '小明', text: '重複的一句。' },
      ] } },
      { id: 'next', data: { type: 'dialogue', dialogueLines: [
        { speaker: '小明', text: '重複的一句。' },
      ] } },
      { id: 'other', data: { type: 'dialogue', dialogueLines: [
        { speaker: '小明', text: '重複的一句。' },
      ] } },
    ],
    edges: [{ source: 'start', target: 'next' }],
  }],
};

test('自訂介面橋接轉送 larch:state 的講者與台詞，且可重複套用', () => {
  const srcdoc = '<html><head></head><body><p data-larch-slot="text"></p></body></html>';
  const bridged = bridgeCustomDialogue(srcdoc);
  assert.match(bridged, /data-larch-preview-dialogue-bridge/);
  assert.ok(bridged.indexOf('parent.parent.postMessage') < bridged.indexOf('</head>'));
  const bridgeScript = bridged.match(/<script data-larch-preview-dialogue-bridge>([\s\S]*?)<\/script>/)[1];
  assert.doesNotThrow(() => new Function(bridgeScript));
  assert.equal(bridgeCustomDialogue(bridged), bridged);
  assert.equal(bridgeCustomDialogue(''), '');
});

test('只接受自訂介面橋接訊息並正規化欄位', () => {
  assert.deepEqual(customDialogueMessage({ type: CUSTOM_DIALOGUE_MESSAGE, text: '你好', speaker: '小明' }), {
    text: '你好', speaker: '小明',
  });
  assert.deepEqual(customDialogueMessage({ type: CUSTOM_DIALOGUE_MESSAGE, text: 12, speaker: null }), {
    text: '', speaker: '',
  });
  assert.equal(customDialogueMessage({ type: 'unrelated' }), null);
});

test('自訂對話以講者與文字比對，並用起點／目前卡片排序重複候選', () => {
  const candidates = locate(project, '小明', '重複的一句。');
  assert.deepEqual(candidates.map(c => c.nodeId), ['start', 'next', 'other']);
  assert.equal(locateCurrent(project, { speaker: '小明', text: '重複的一句。' })[0].nodeId, 'start');
  assert.equal(prioritizeMatches(project, candidates, null, 'other')[0].nodeId, 'other');
});

test('目前卡片最後一句之後，重複台詞優先選唯一相連的下一張卡', () => {
  const candidates = locate(project, '小明', '重複的一句。');
  const current = candidates.find(c => c.nodeId === 'start');
  assert.equal(prioritizeMatches(project, candidates, current)[0].nodeId, 'next');
});
