import { locate } from './match.js';

export const CUSTOM_DIALOGUE_MESSAGE = 'larch-preview:custom-dialogue-line';

const BRIDGE_MARKER = 'data-larch-preview-dialogue-bridge';

// Larch emits this event after it applies each larch-interface-state message.
// Forward only the text and speaker to the shell; the custom frame is sandboxed
// without allow-same-origin, so its document cannot be read by the shell.
export function bridgeCustomDialogue(srcdoc) {
  if (typeof srcdoc !== 'string' || !srcdoc || srcdoc.includes(BRIDGE_MARKER)) return srcdoc;
  const bridge = `<script ${BRIDGE_MARKER}>(function(){addEventListener('larch:state',function(event){const state=event.detail||{};const text=typeof state.text==='string'?state.text:Array.isArray(state.runs)?state.runs.map(run=>typeof run?.text==='string'?run.text:'').join(''):'';const speaker=typeof state.speaker==='string'?state.speaker:'';parent.parent.postMessage({type:'${CUSTOM_DIALOGUE_MESSAGE}',speaker,text},'*')})})();</script>`;
  if (/<\/head\s*>/i.test(srcdoc)) return srcdoc.replace(/<\/head\s*>/i, `${bridge}</head>`);
  if (/<\/body\s*>/i.test(srcdoc)) return srcdoc.replace(/<\/body\s*>/i, `${bridge}</body>`);
  return srcdoc + bridge;
}

export function customDialogueMessage(data) {
  if (!data || data.type !== CUSTOM_DIALOGUE_MESSAGE) return null;
  return {
    speaker: typeof data.speaker === 'string' ? data.speaker : '',
    text: typeof data.text === 'string' ? data.text : '',
  };
}

// The interface protocol includes rendered text and speaker, but not node or
// line IDs. Use an existing position as context, then adjacent board edges,
// then the start card. The exact text match remains the source of the candidate.
export function prioritizeMatches(project, candidates, previous = null, preferredNodeId = null) {
  if (!candidates.length) return [];
  let chosen;

  if (previous) {
    const sameNode = candidates.filter(c => c.nodeId === previous.nodeId)
      .sort((a, b) => a.lineIndex - b.lineIndex);
    chosen = sameNode.find(c => c.lineIndex > previous.lineIndex);
    if (!chosen) {
      const nextIds = new Set((project.boards || [])
        .filter(b => !previous.boardId || b.id === previous.boardId)
        .flatMap(b => b.edges || [])
        .filter(e => e.source === previous.nodeId)
        .map(e => e.target));
      const next = candidates.filter(c => c.lineIndex === 0 && nextIds.has(c.nodeId));
      if (next.length === 1) [chosen] = next;
    }
    if (!chosen) chosen = sameNode.find(c => c.lineIndex === previous.lineIndex);
  }

  if (!chosen && preferredNodeId) chosen = candidates.find(c => c.nodeId === preferredNodeId);
  if (!chosen) {
    const startIds = new Set((project.boards || []).flatMap(b => (b.nodes || [])
      .filter(n => n.data?.start).map(n => n.id)));
    chosen = candidates.find(c => startIds.has(c.nodeId));
  }
  chosen ||= candidates[0];
  return [chosen, ...candidates.filter(c => c !== chosen)];
}

export function locateCurrent(project, shown, previous = null, preferredNodeId = null) {
  if (!shown) return [];
  return prioritizeMatches(project, locate(project, shown.speaker, shown.text), previous, preferredNodeId);
}
