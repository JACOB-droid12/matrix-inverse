async () => {
  const React = (await import('/node_modules/.vite/deps/react.js')).default;
  const ReactDOM = (await import('/node_modules/.vite/deps/react-dom_client.js')).default;
  const { ExplorationPanel } = await import('/src/components/ExplorationPanel.tsx');
  const settle = () => new Promise(resolve => setTimeout(resolve, 30));
  const checks = [];
  const assert = (value, label) => { if (!value) throw new Error(label); checks.push(label); };
  const host = document.createElement('div'); document.body.replaceChildren(host);
  const root = ReactDOM.createRoot(host);
  const originalFetch = window.fetch;
  let branch = { id: 'branch', jobId: 'test-job', revision: 0, matrix: [['2','1','1','0'],['1','3','0','1']], operations: [], complete: false };
  const operation = { kind: 'swap', target: 0, source: 1, factor: null };
  let draft = null;
  let createCount = 0;
  let deferredPath = '';
  let deferred = null;
  let incorrectSubmission = false;
  const response = data => new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } });
  window.fetch = async (path, options = {}) => {
    if (!String(path).startsWith('/api/explorations')) return originalFetch(path, options);
    const payload = options.body ? JSON.parse(options.body) : {};
    let data;
    if (path === '/api/explorations') { createCount++; data = branch; }
    else if (path.includes('/goal?')) data = { status:'working', text:'Make the first pivot one.', suggestion:null };
    else if (path.endsWith('/practice-preview')) data = { token:'practice-token', revision:branch.revision, operation:payload.operation, description:'Swap R1 with R2.', affectedRows:[0,1], columnCount:4 };
    else if (path.endsWith('/practice-hint')) data = {level:1,text:'DELAYED_HINT'};
    else if (path.endsWith('/preview')) data = {token:'preview-token', revision:branch.revision, operation, description:'Swap R1 with R2.',before:branch.matrix,after:[['919','1','1','0'],['1','3','0','1']]};
    else if (path.endsWith('/practice-submit') && incorrectSubmission) {
      incorrectSubmission=false;
      data={correct:false,diagnostics:[{row:0,column:2,category:'identity_block_unchanged'}]};
    } else if (path.endsWith('/apply') || path.endsWith('/practice-submit')) {
      branch = {...branch, revision:branch.revision+1, operations:[...branch.operations, operation]};
      data = path.endsWith('/practice-submit') ? {correct:true, diagnostics:[],state:branch} : branch;
    } else if (path.endsWith('/undo')) { branch={...branch,revision:branch.revision+1,operations:[]};data=branch; }
    else data=branch;
    if (String(path).endsWith(deferredPath) && deferredPath) {
      return new Promise((resolve,reject) => {
        deferred = { signal:options.signal, finish:() => resolve(response(data)), fail:() => reject(new TypeError('response lost')) };
        options.signal?.addEventListener('abort', () => reject(new DOMException('Aborted','AbortError')), {once:true});
      });
    }
    if(options.signal?.aborted) throw new DOMException('Aborted','AbortError');
    return response(data);
  };
  let activity = 'practice'; let active = true;
  const render = async () => { root.render(React.createElement(ExplorationPanel,{jobId:'test-job',activity,active,onChange:()=>{},onPracticeDraft:next=>{draft=next;}}));await settle();await settle(); };
  const button = name => [...host.querySelectorAll('button')].find(node => node.textContent.trim()===name);
  const click = async name => { const node=button(name);if(!node || node.disabled)throw new Error('Unavailable button: '+name);node.click();await settle(); };
  try {
    await render();
    assert(!host.querySelector('.exploration-activities'),'Controlled panel omits its duplicate activity switch');
    const workspace=host.querySelector('.exploration-math-workspace');
    assert(workspace.firstElementChild.classList.contains('exploration-current'),'Source matrix is first in DOM reading order');
    assert(workspace.children[1].querySelector('.exploration-controls'),'Operation form occupies the companion working region');
    assert(!host.querySelector('.exploration-guidance').open,'Guidance is quiet by default while remaining mounted');
    await click('Start this operation');
    assert(!host.querySelector('.exploration-row-picks'),'Active Practice omits unused row drag controls');
    assert(workspace.children[1].querySelector('.exploration-practice'),'Active answers replace the operation form in the same companion region');
    assert(host.querySelectorAll('.practice-answer-grid input').length===8,'Practice requires every affected column across both blocks');
    const input=host.querySelector('.practice-answer-grid input');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,'-7/13');
    input.dispatchEvent(new Event('input',{bubbles:true}));await settle();
    assert(draft.answers[0][0]==='-7/13','Raw fractional draft is saved as typed');
    incorrectSubmission=true;await click('Check all entries');
    assert(host.querySelector('.practice-feedback').textContent.includes('accepted matrix is unchanged'),'Local diagnostics carry preserved-work reassurance');
    assert(![...host.querySelectorAll('.exploration-status')].some(node=>node.textContent.includes('Some entries need another look')),'Incorrect entries do not add a duplicate status band');
    assert(host.querySelector('.practice-answer-grid input').value==='-7/13','Incorrect submission preserves the typed draft');
    const guidance=host.querySelector('.exploration-guidance');guidance.querySelector('summary').click();await settle();
    assert(guidance.open,'Guidance reveals help without replacing the draft');
    guidance.querySelector('summary').click();await settle();
    assert(host.querySelector('.practice-answer-grid input').value==='-7/13','Closing guidance preserves raw input');
    guidance.querySelector('summary').click();await settle();
    deferredPath='/practice-hint';await click('Why this step?');const hint=deferred;
    activity='explore';await render();
    assert(hint.signal.aborted,'Leaving Practice aborts a pending hint');
    assert(host.querySelector('.exploration-guidance').open,'Guidance disclosure remains open across activity changes');
    assert(!host.textContent.includes('DELAYED_HINT'),'Cancelled hint never enters another activity');
    activity='practice';await render();
    await click('Restore unfinished practice');
    assert(host.querySelector('.practice-answer-grid input').value==='-7/13','Returning to Practice restores its raw draft through a fresh goal');
    deferredPath='/practice-submit';await click('Check all entries');const submit=deferred;
    active=false;await render();
    assert(!submit.signal.aborted,'Switching to Watch does not abort an in-flight Practice mutation');
    assert(host.querySelector('.exploration-panel').hidden,'Inactive panel is hidden while remaining mounted');
    submit.finish();await settle();deferredPath='';active=true;activity='explore';await render();
    assert(host.querySelector('.exploration-current-heading').textContent.includes('1 operation applied'),'Practice mutation adopts its confirmed result while Watch is active');
    deferredPath='/preview';await click('Preview change');const previewRequest=deferred;
    activity='practice';await render();
    assert(previewRequest.signal.aborted,'Entering Practice aborts an Explore preview');
    assert(!host.querySelector('.exploration-preview')&&!host.textContent.includes('919'),'Practice DOM excludes Explore expected results');
    activity='explore';deferredPath='';await render();await click('Preview change');
    assert(host.querySelectorAll('.exploration-preview .matrix-figure').length===1,'Explore preview uses the current source plus one after matrix');
    deferredPath='/apply';await click('Apply operation');const apply=deferred;
    active=false;await render();assert(!apply.signal.aborted,'Switching to Watch does not abort an in-flight Explore mutation');
    apply.finish();await settle();deferredPath='';active=true;await render();
    assert(host.querySelector('.exploration-current-heading').textContent.includes('2 operations applied'),'Explore mutation result is adopted across activity changes');
    await click('Undo last');
    assert(host.querySelector('.exploration-current-heading').textContent.includes('0 operations applied'),'Undo receives a fresh usable controller after returning from Watch');
    activity='practice';await render();deferredPath='/practice-preview';
    await click('Start this operation');const practicePreview=deferred;
    active=false;await render();
    assert(practicePreview.signal.aborted,'Leaving Practice for Watch aborts an unfinished goal preview');
    assert(draft!==null,'An unfinished goal preview preserves its initial raw draft');
    deferredPath='';active=true;await render();await click('Restore unfinished practice');
    assert(host.querySelectorAll('.practice-answer-grid input').length===8,'An interrupted goal is restored with a fresh Practice token');
    deferredPath='/practice-submit';await click('Check all entries');const lostSubmission=deferred;
    active=false;await render();lostSubmission.fail();await settle();
    active=true;await render();
    assert(button('Refresh learner path') && !button('Refresh learner path').disabled,'A lost Practice mutation response requires authoritative refresh');
    assert(draft!==null,'A lost Practice mutation response preserves its raw draft');
    deferredPath='';await click('Refresh learner path');
    assert(!button('Refresh learner path'),'Authoritative refresh resolves the ambiguous mutation');
    assert(createCount===1,'Activity changes preserve one exact branch identity');
    return {checks,passed:checks.length};
  } finally { root.unmount();window.fetch=originalFetch; }
}
