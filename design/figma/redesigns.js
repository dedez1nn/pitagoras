// Pitágoras · três variações do painel "Mês", cada uma em versão clara e escura.
//
// Como rodar: abra o arquivo "Pitágoras - Redesigns" no Figma, abra o plugin
// Scripter (Plugins > Scripter), cole este arquivo inteiro e clique em Run.
// Pode rodar de novo: cada página é limpa e refeita, e as variáveis e
// estilos de texto de cada tema são recriados.
//
// Para cada tema o script cria: uma página, duas coleções de variáveis de cor
// ("<Tema> · Claro" e "<Tema> · Escuro"), estilos de texto "<Tema>/...",
// componentes (Botão, Selo, Aba, Indicador, Linha de categoria, Legenda,
// Cabeçalho de seção, ícones) e o dashboard em dois frames: o claro, montado
// com os componentes, e o escuro, um clone com as cores religadas às
// variáveis da coleção escura.

const TEMAS = [
  {
    page: 'Ágora', layout: 'agora', radius: 2,
    nota: 'Claro, centralizado e simétrico. Marcellus nos títulos, Gilda Display nos valores, Jost no texto.',
    cores: { // [claro, escuro]
      fundo: ['#F1EBDD', '#2E332C'], texto: ['#343A32', '#F1EBDD'], suave: ['#5E625A', '#B9B4A6'],
      linha: ['#DED3BE', '#474E44'], primaria: ['#343A32', '#F1EBDD'], 'sobre-primaria': ['#F1EBDD', '#343A32'],
      ok: ['#66745A', '#A3B092'], limite: ['#C1A36B', '#C1A36B'], estouro: ['#A65F45', '#D9967B'], destaque: ['#C1A36B', '#C1A36B'],
    },
    fonts: { titulo: ['Marcellus', 'Regular'], valor: ['Gilda Display', 'Regular'], sub: ['Gilda Display', 'Regular'], sans: ['Jost', 'Regular'], sansM: ['Jost', 'Medium'], sansB: ['Jost', 'SemiBold'] },
    sizes: { display: [96, 104, -2], valor: [32, 38, 0], valorP: [20, 26, 0], sub: [22, 28, 0], titulo: [26, 32, 4], mes: [22, 28, 2], rotulo: [11, 16, 22], corpo: [15, 22, 0], forte: [15, 22, 0], legenda: [12, 18, 1], selo: [11, 14, 2] },
    tituloCase: 'ORIGINAL',
    aba: { mode: 'underline', ativa: 'texto', inativa: 'suave', marca: 'destaque' },
    ind: { rot: 'suave', val: 'texto', det: 'suave', align: 'CENTER' },
    row: { w: 1120, nome: 180, val: 220, pct: 72, gap: 32 },
  },
  {
    page: 'Oliveira', layout: 'oliveira', radius: 999,
    nota: 'Painel lateral oliva com resumo e navegação; análise à direita. Spectral nos títulos e valores, Manrope no texto.',
    cores: {
      fundo: ['#F1EBDD', '#2B3028'], texto: ['#343A32', '#F1EBDD'], suave: ['#5E625A', '#B9B4A6'],
      linha: ['#DED3BE', '#454C42'], primaria: ['#A65F45', '#D9967B'], 'sobre-primaria': ['#F1EBDD', '#2B3028'],
      ok: ['#66745A', '#A3B092'], limite: ['#C1A36B', '#C1A36B'], estouro: ['#A65F45', '#D9967B'], destaque: ['#C1A36B', '#C1A36B'],
      painel: ['#525E48', '#3A4335'], 'sobre-painel': ['#F1EBDD', '#F1EBDD'], 'sobre-painel-suave': ['#DED3BE', '#CFC6B2'],
    },
    fonts: { titulo: ['Spectral', 'Light'], valor: ['Spectral', 'Regular'], sub: ['Spectral', 'Light Italic'], sans: ['Manrope', 'Regular'], sansM: ['Manrope', 'Medium'], sansB: ['Manrope', 'SemiBold'] },
    sizes: { display: [60, 68, -2], valor: [28, 34, -1], valorP: [18, 24, 0], sub: [20, 28, 0], titulo: [30, 36, -1], mes: [22, 28, 0], rotulo: [11, 16, 14], corpo: [14, 20, 0], forte: [14, 20, 0], legenda: [12, 16, 0], selo: [11, 14, 0] },
    tituloCase: 'ORIGINAL',
    aba: { mode: 'side', w: 304, ativa: 'sobre-painel', inativa: 'sobre-painel-suave', marca: 'destaque', bg: 'painel' },
    ind: { rot: 'sobre-painel-suave', val: 'sobre-painel', det: 'sobre-painel-suave', bg: 'painel' },
    row: { w: 880, nome: 150, val: 200, pct: 64, gap: 24 },
  },
  {
    page: 'Noite Egeia', layout: 'noite', radius: 4,
    nota: 'Pensado primeiro no escuro: carvão com ouro. Gasto e queima lado a lado. Cinzel nos títulos, Newsreader nos valores, Alegreya Sans no texto.',
    cores: {
      fundo: ['#F1EBDD', '#343A32'], texto: ['#343A32', '#F1EBDD'], suave: ['#5E625A', '#B9B4A6'],
      linha: ['#DED3BE', '#4A5147'], primaria: ['#C1A36B', '#C1A36B'], 'sobre-primaria': ['#343A32', '#343A32'],
      ok: ['#66745A', '#A3B092'], limite: ['#C1A36B', '#C1A36B'], estouro: ['#A65F45', '#D9967B'], destaque: ['#C1A36B', '#C1A36B'],
    },
    fonts: { titulo: ['Cinzel', 'Regular'], valor: ['Newsreader', 'Regular'], sub: ['Newsreader', 'Italic'], sans: ['Alegreya Sans', 'Regular'], sansM: ['Alegreya Sans', 'Medium'], sansB: ['Alegreya Sans', 'Bold'] },
    sizes: { display: [84, 88, -2], valor: [30, 36, 0], valorP: [19, 24, 0], sub: [22, 28, 0], titulo: [20, 28, 12], mes: [18, 24, 8], rotulo: [11, 16, 18], corpo: [15, 22, 0], forte: [15, 22, 0], legenda: [13, 18, 0], selo: [11, 14, 0] },
    tituloCase: 'ORIGINAL',
    aba: { mode: 'underline', ativa: 'texto', inativa: 'suave', marca: 'destaque' },
    ind: { rot: 'suave', val: 'texto', det: 'suave' },
    row: { w: 1200, nome: 200, val: 240, pct: 80, gap: 40 },
  },
];

const KPIS = [['Lançamentos', '14', 'em 30 dias'], ['Média por dia', 'R$ 27,65', 'teto R$ 60,00'], ['IOF pago', 'R$ 8,03', 'compras em USD']];
const CATS = [['Investimento', 'R$ 1.100,00', 'R$ 180,00', 611, 'Dentro'], ['Educação', 'R$ 83,17', 'R$ 270,00', 31, 'Dentro'], ['Lazer', 'R$ 40,00', 'R$ 630,00', 6, 'Dentro'], ['Assinaturas', 'R$ 237,32', 'R$ 540,00', 44, 'Dentro'], ['Jogos', 'R$ 192,60', 'R$ 180,00', 107, 'Estourou']];
const TABS = [['Mês', '1', true], ['Lançamentos', '14'], ['Assinaturas', '7'], ['Investir'], ['Relatório']];
const ICONS = {
  'Mais': '<path d="M5 12h14"/><path d="M12 5v14"/>',
  'Câmera': '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/>',
  'Extrato': '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M7 10l5 5 5-5"/><path d="M12 15V3"/>',
  'Banco': '<path d="M3 22h18"/><path d="M6 18v-7"/><path d="M10 18v-7"/><path d="M14 18v-7"/><path d="M18 18v-7"/><path d="M12 2l8 5H4z"/>',
  'Imagem': '<rect width="18" height="18" x="3" y="3" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.1-3.1a2 2 0 0 0-2.8 0L6 21"/>',
  'Atualizar': '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
  'Anterior': '<path d="m15 18-6-6 6-6"/>',
  'Próximo': '<path d="m9 18 6-6-6-6"/>',
  'Lixeira': '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
};

const hex = h => ({ r: parseInt(h.slice(1, 3), 16) / 255, g: parseInt(h.slice(3, 5), 16) / 255, b: parseInt(h.slice(5, 7), 16) / 255 });
const fk = { display: 'valor', valor: 'valor', valorP: 'valor', sub: 'sub', titulo: 'titulo', mes: 'titulo', rotulo: 'sansM', corpo: 'sans', forte: 'sansM', legenda: 'sans', selo: 'sansB' };

async function construir(CFG, pagina) {
  await figma.setCurrentPageAsync(pagina);
  for (const c of [...pagina.children]) c.remove();
  for (const c of await figma.variables.getLocalVariableCollectionsAsync()) if (c.name.startsWith(CFG.page + ' · ')) c.remove();
  for (const s of await figma.getLocalTextStylesAsync()) if (s.name.startsWith(CFG.page + '/')) s.remove();

  // ---------- variáveis: uma coleção por tema e por modo (o plano Starter tem um modo por coleção)
  const V = {}, VD = {};
  for (const [nome, alvo, idx] of [['Claro', V, 0], ['Escuro', VD, 1]]) {
    const col = figma.variables.createVariableCollection(CFG.page + ' · ' + nome);
    col.renameMode(col.modes[0].modeId, nome);
    for (const [k, par] of Object.entries(CFG.cores)) {
      const v = figma.variables.createVariable(k, col, 'COLOR');
      v.setValueForMode(col.modes[0].modeId, hex(par[idx]));
      v.scopes = ['FRAME_FILL', 'SHAPE_FILL', 'TEXT_FILL', 'STROKE_COLOR'];
      alvo[k] = v;
    }
  }
  const P = (r, op) => { const p = JSON.parse(JSON.stringify(figma.variables.setBoundVariableForPaint({ type: 'SOLID', color: { r: 0, g: 0, b: 0 } }, 'color', V[r]))); if (op != null) p.opacity = op; return p; };

  // ---------- estilos de texto
  await Promise.all(Object.values(CFG.fonts).map(([family, style]) => figma.loadFontAsync({ family, style })));
  const S = {};
  for (const [role, [size, lh, ls]] of Object.entries(CFG.sizes)) {
    const s = figma.createTextStyle(); s.name = CFG.page + '/' + role;
    const [family, style] = CFG.fonts[fk[role]];
    s.fontName = { family, style }; s.fontSize = size;
    s.lineHeight = { unit: 'PIXELS', value: lh }; s.letterSpacing = { unit: 'PERCENT', value: ls };
    if (role === 'rotulo') s.textCase = 'UPPER';
    if (role === 'titulo' || role === 'mes') s.textCase = CFG.tituloCase;
    S[role] = s.id;
  }

  // ---------- utilitários
  const T = async (s, st, cor, name) => { const t = figma.createText(); await t.setTextStyleIdAsync(S[st]); t.characters = s; t.fills = [P(cor)]; t.name = name || s; return t; };
  const AL = (dir = 'HORIZONTAL', props = {}) => { const f = figma.createFrame(); f.layoutMode = dir; f.primaryAxisSizingMode = 'AUTO'; f.counterAxisSizingMode = 'AUTO'; f.fills = []; f.clipsContent = false; Object.assign(f, props); return f; };
  const add = (p, c) => { p.appendChild(c); return c; };
  const pad = (n, v, h) => { n.paddingTop = n.paddingBottom = v; n.paddingLeft = n.paddingRight = h; };
  const FILL = n => { n.layoutSizingHorizontal = 'FILL'; return n; };
  const setP = (inst, o) => { const props = inst.componentProperties; const m = {}; for (const [k, v] of Object.entries(o)) { const key = Object.keys(props).find(p => p === k || p.startsWith(k + '#')); if (!key) throw new Error('prop ' + k + ' em ' + inst.name); m[key] = v; } inst.setProperties(m); };
  const strokeAll = (node, r) => { for (const n of node.findAll(n => n.type !== 'TEXT' && 'strokes' in n && n.strokes.length > 0)) n.strokes = [P(r)]; };
  const hline = (len, role, op) => { const s = figma.createRectangle(); s.name = 'Divisória'; s.resize(len, 1); s.fills = [P(role, op)]; return s; };
  const vline = (len, role, op) => { const s = figma.createRectangle(); s.name = 'Divisória'; s.resize(1, len); s.fills = [P(role, op)]; return s; };
  const spacer = h => { const sp = figma.createFrame(); sp.name = 'Espaço'; sp.fills = []; sp.resize(10, h); return sp; };
  const borda = (n, role, lados) => { n.strokes = [P(role)]; n.strokeAlign = 'INSIDE'; n.strokeTopWeight = lados.t || 0; n.strokeBottomWeight = lados.b || 0; n.strokeLeftWeight = lados.l || 0; n.strokeRightWeight = lados.r || 0; };

  // ---------- componentes
  const board = AL('VERTICAL', { name: 'Componentes', itemSpacing: 40 }); pad(board, 48, 48); board.fills = [P('fundo')];
  const I = {};
  const iconRow = add(board, AL('HORIZONTAL', { name: 'Ícones', itemSpacing: 20 }));
  for (const [n, b] of Object.entries(ICONS)) {
    const f = figma.createNodeFromSvg(`<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#000000" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${b}</svg>`);
    iconRow.appendChild(f);
    const c = figma.createComponentFromNode(f); c.name = 'Ícone/' + n; c.fills = []; strokeAll(c, 'texto'); I[n] = c;
  }
  const comp = (name, dir = 'HORIZONTAL') => { const c = figma.createComponent(); c.name = name; c.layoutMode = dir; c.primaryAxisSizingMode = 'AUTO'; c.counterAxisSizingMode = 'AUTO'; c.fills = []; return c; };
  const combine = (arr, name, dir, gap, bg) => { const s = figma.combineAsVariants(arr, board); s.name = name; s.layoutMode = dir; s.itemSpacing = gap; pad(s, 20, 20); s.primaryAxisSizingMode = 'AUTO'; s.counterAxisSizingMode = 'AUTO'; s.fills = bg ? [P(bg)] : []; s.strokes = [P('linha')]; s.dashPattern = [4, 4]; s.cornerRadius = 8; return s; };

  // Botão
  const bs = [];
  for (const [t, fill, fg, st, v, h] of [['Primário', 'primaria', 'sobre-primaria', null, 11, 20], ['Secundário', null, 'texto', null, 10, 12], ['Perigo', null, 'estouro', 'estouro', 10, 16], ['Ícone', null, 'texto', null, 10, 10]]) {
    const b = comp('Tipo=' + t); b.counterAxisAlignItems = 'CENTER'; b.itemSpacing = 8; pad(b, v, h); b.cornerRadius = CFG.radius;
    b.fills = fill ? [P(fill)] : [];
    if (st) { b.strokes = [P(st)]; b.strokeWeight = 1; b.strokeAlign = 'INSIDE'; }
    const ic = add(b, I[t === 'Perigo' ? 'Lixeira' : 'Mais'].createInstance()); ic.name = 'Ícone';
    if (fg !== 'texto') strokeAll(ic, fg);
    const tx = add(b, await T('Botão', 'forte', fg, 'Rótulo')); if (t === 'Ícone') tx.visible = false;
    board.appendChild(b); bs.push(b);
  }
  const BTN = combine(bs, 'Botão', 'HORIZONTAL', 24);
  { const r = BTN.addComponentProperty('Rótulo', 'TEXT', 'Botão'), i = BTN.addComponentProperty('Ícone', 'INSTANCE_SWAP', I.Mais.id), m = BTN.addComponentProperty('Mostrar ícone', 'BOOLEAN', true);
    for (const v of BTN.children) { v.findOne(n => n.name === 'Rótulo').componentPropertyReferences = { characters: r }; v.findOne(n => n.name === 'Ícone').componentPropertyReferences = { mainComponent: i, visible: m }; } }
  BTN.description = 'Primário: a ação principal (Lançar). Secundário: ações de texto. Perigo: só na zona de risco. Ícone: utilitários.';
  const btn = (t, rot, ic, cor) => {
    const b = BTN.children.find(c => c.name === 'Tipo=' + t).createInstance(); const o = {};
    if (rot) o['Rótulo'] = rot; if (ic) o['Ícone'] = I[ic].id; setP(b, o);
    if (t === 'Primário') strokeAll(b, 'sobre-primaria'); if (t === 'Perigo') strokeAll(b, 'estouro');
    if (cor) { strokeAll(b, cor); const l = b.findOne(n => n.name === 'Rótulo'); if (l) l.fills = [P(cor)]; }
    b.name = 'Botão · ' + (rot || ic); return b;
  };

  // Selo
  const ss = [];
  for (const [t, bg, op, fg] of [['Neutro', 'linha', 1, 'suave'], ['Alerta', 'estouro', 0.16, 'estouro']]) {
    const s = comp('Tom=' + t); pad(s, 2, 7); s.cornerRadius = 999; s.fills = [P(bg, op)];
    s.appendChild(await T('14', 'selo', fg, 'Valor')); board.appendChild(s); ss.push(s);
  }
  const SELO = combine(ss, 'Selo', 'HORIZONTAL', 16);
  { const v = SELO.addComponentProperty('Valor', 'TEXT', '14'); for (const c of SELO.children) c.findOne(n => n.type === 'TEXT').componentPropertyReferences = { characters: v }; }

  // Aba
  const A = CFG.aba, ab = [];
  for (const est of ['Ativa', 'Inativa']) {
    const a = comp('Estado=' + est); a.counterAxisAlignItems = 'CENTER'; a.itemSpacing = 8;
    if (A.mode === 'underline') { a.paddingBottom = 16; a.paddingTop = 4; } else { pad(a, 10, 16); a.primaryAxisSizingMode = 'FIXED'; a.resize(A.w, 40); }
    if (est === 'Ativa') { if (A.mode === 'underline') borda(a, A.marca, { b: 2 }); else { borda(a, A.marca, { l: 2 }); a.fills = [P(A.ativa, 0.08)]; } }
    add(a, await T('Mês', est === 'Ativa' ? 'forte' : 'corpo', est === 'Ativa' ? A.ativa : A.inativa, 'Rótulo'));
    if (A.mode === 'side') { const sp = add(a, figma.createFrame()); sp.name = 'Espaço'; sp.fills = []; sp.resize(1, 1); sp.layoutGrow = 1; }
    const se = add(a, SELO.children[0].createInstance()); se.name = 'Contador'; se.isExposedInstance = true;
    board.appendChild(a); ab.push(a);
  }
  const ABA = combine(ab, 'Aba', A.mode === 'side' ? 'VERTICAL' : 'HORIZONTAL', A.mode === 'side' ? 8 : 32, A.bg);
  { const r = ABA.addComponentProperty('Rótulo', 'TEXT', 'Mês'), c = ABA.addComponentProperty('Mostrar contador', 'BOOLEAN', true);
    for (const v of ABA.children) { v.findOne(n => n.name === 'Rótulo').componentPropertyReferences = { characters: r }; v.findOne(n => n.name === 'Contador').componentPropertyReferences = { visible: c }; } }

  // Indicador
  const IND = comp('Indicador', 'VERTICAL'); IND.itemSpacing = 6; IND.counterAxisAlignItems = CFG.ind.align || 'MIN';
  for (const [nm, st, r, s] of [['Rótulo', 'rotulo', CFG.ind.rot, 'Lançamentos'], ['Valor', 'valor', CFG.ind.val, '14'], ['Detalhe', 'legenda', CFG.ind.det, 'em 30 dias']]) {
    const t = add(IND, await T(s, st, r, nm)); if (CFG.ind.align === 'CENTER') t.textAlignHorizontal = 'CENTER';
  }
  if (CFG.ind.bg) { const w = add(board, AL('HORIZONTAL', { name: 'Indicador sobre painel' })); pad(w, 20, 20); w.fills = [P(CFG.ind.bg)]; w.appendChild(IND); } else board.appendChild(IND);
  { const r = IND.addComponentProperty('Rótulo', 'TEXT', 'Lançamentos'), v = IND.addComponentProperty('Valor', 'TEXT', '14'), d = IND.addComponentProperty('Detalhe', 'TEXT', 'em 30 dias');
    IND.children[0].componentPropertyReferences = { characters: r }; IND.children[1].componentPropertyReferences = { characters: v }; IND.children[2].componentPropertyReferences = { characters: d }; }

  // Linha de categoria
  const R = CFG.row, TR = R.w - R.nome - R.val - R.pct - 3 * R.gap, ls = [];
  for (const [s, bar, pc] of [['Dentro', 'ok', 'ok'], ['No limite', 'limite', 'texto'], ['Estourou', 'estouro', 'estouro']]) {
    const l = comp('Status=' + s); l.counterAxisAlignItems = 'CENTER'; l.itemSpacing = R.gap; l.primaryAxisSizingMode = 'FIXED'; l.resize(R.w, 40); pad(l, 10, 0);
    const n = add(l, await T('Educação', 'forte', 'texto', 'Categoria')); n.textAutoResize = 'HEIGHT'; n.resize(R.nome, n.height);
    const tr = add(l, AL('HORIZONTAL', { name: 'Trilha' })); tr.fills = [P('linha')]; tr.cornerRadius = 3; tr.primaryAxisSizingMode = 'FIXED'; tr.counterAxisSizingMode = 'FIXED'; tr.resize(TR, 6); tr.layoutGrow = 1; tr.clipsContent = true;
    const f = add(tr, figma.createRectangle()); f.name = 'Preenchimento'; f.fills = [P(bar)]; f.cornerRadius = 3; f.layoutGrow = 1; f.layoutSizingVertical = 'FILL'; tr.paddingRight = Math.round(TR * 0.69);
    const v = add(l, await T('R$ 83,17 de R$ 270,00', 'corpo', 'suave', 'Valores')); v.textAutoResize = 'HEIGHT'; v.resize(R.val, v.height); v.textAlignHorizontal = 'RIGHT';
    const p = add(l, await T('31%', 'valorP', pc, 'Percentual')); p.textAutoResize = 'HEIGHT'; p.resize(R.pct, p.height); p.textAlignHorizontal = 'RIGHT';
    board.appendChild(l); ls.push(l);
  }
  const LIN = combine(ls, 'Linha de categoria', 'VERTICAL', 8);
  { const c = LIN.addComponentProperty('Categoria', 'TEXT', 'Educação'), v = LIN.addComponentProperty('Valores', 'TEXT', 'R$ 83,17 de R$ 270,00'), p = LIN.addComponentProperty('Percentual', 'TEXT', '31%');
    for (const x of LIN.children) { x.findOne(n => n.name === 'Categoria').componentPropertyReferences = { characters: c }; x.findOne(n => n.name === 'Valores').componentPropertyReferences = { characters: v }; x.findOne(n => n.name === 'Percentual').componentPropertyReferences = { characters: p }; } }
  LIN.description = 'Trilha cheia = 100% do orçado. O preenchimento é o padding direito da Trilha: largura × (1 − percentual), mínimo 0. (O Figma ignora redimensionar camadas dentro de instâncias.)';

  // Legenda
  const lg = [];
  for (const [s, c] of [['Dentro', 'ok'], ['No limite', 'limite'], ['Estourou', 'estouro']]) {
    const g = comp('Status=' + s); g.counterAxisAlignItems = 'CENTER'; g.itemSpacing = 8;
    const d = add(g, figma.createEllipse()); d.name = 'Marca'; d.resize(8, 8); d.fills = [P(c)];
    add(g, await T(s.toLowerCase(), 'legenda', 'suave', 'Rótulo')); board.appendChild(g); lg.push(g);
  }
  const LEG = combine(lg, 'Legenda', 'HORIZONTAL', 24);
  { const r = LEG.addComponentProperty('Rótulo', 'TEXT', 'dentro'); for (const v of LEG.children) v.findOne(n => n.name === 'Rótulo').componentPropertyReferences = { characters: r }; }

  // Cabeçalho de seção
  const CAB = comp('Cabeçalho de seção'); CAB.primaryAxisSizingMode = 'FIXED'; CAB.resize(R.w, 40); CAB.primaryAxisAlignItems = 'SPACE_BETWEEN'; CAB.counterAxisAlignItems = 'BASELINE';
  add(CAB, await T('Orçamento por categoria', 'titulo', 'texto', 'Título'));
  add(CAB, await T('Clique numa categoria para filtrar os lançamentos', 'legenda', 'suave', 'Detalhe'));
  board.appendChild(CAB);
  { const t = CAB.addComponentProperty('Título', 'TEXT', 'Orçamento por categoria'), d = CAB.addComponentProperty('Detalhe', 'TEXT', 'Clique numa categoria para filtrar os lançamentos'), m = CAB.addComponentProperty('Mostrar detalhe', 'BOOLEAN', true);
    CAB.children[0].componentPropertyReferences = { characters: t }; CAB.children[1].componentPropertyReferences = { characters: d, visible: m }; }

  // ---------- blocos do dashboard
  async function marca(cor) {
    const m = AL('HORIZONTAL', { name: 'Marca', itemSpacing: 10 }); m.counterAxisAlignItems = 'CENTER';
    const t = add(m, figma.createNodeFromSvg('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16"><path d="M1 15V1l14 14z" fill="#000000"/></svg>'));
    t.name = 'Símbolo'; t.fills = []; for (const n of t.findAll(n => 'fills' in n && n.fills.length)) n.fills = [P('destaque')];
    add(m, await T('Pitágoras', 'mes', cor, 'Nome')); return m;
  }
  async function seletor(cor, suave) {
    const s = AL('HORIZONTAL', { name: 'Seletor de mês', itemSpacing: 2 }); s.counterAxisAlignItems = 'CENTER';
    add(s, btn('Ícone', null, 'Anterior', cor));
    const p = add(s, AL('VERTICAL', { name: 'Mês e ciclo' })); pad(p, 0, 6);
    add(p, await T('Dezembro de 2026', 'mes', cor, 'Mês')); add(p, await T('fatura de 19/11 a 18/12', 'legenda', suave, 'Ciclo'));
    add(s, btn('Ícone', null, 'Próximo', cor)); return s;
  }
  async function lancar() {
    const l = AL('HORIZONTAL', { name: 'Lançar', itemSpacing: 8 }); l.counterAxisAlignItems = 'CENTER';
    add(l, btn('Primário', 'Lançar', 'Mais'));
    const k = add(l, AL('HORIZONTAL', { name: 'Atalho' })); pad(k, 2, 6); k.cornerRadius = 4; k.fills = [P('linha')];
    add(k, await T('A', 'selo', 'suave', 'Tecla')); return l;
  }
  async function importar() {
    const imp = AL('HORIZONTAL', { name: 'Importar', itemSpacing: 4 }); imp.counterAxisAlignItems = 'CENTER'; imp.paddingBottom = 8;
    add(imp, await T('Importar', 'rotulo', 'suave', 'Rótulo'));
    add(imp, btn('Secundário', 'Prints', 'Câmera')); add(imp, btn('Secundário', 'Extrato', 'Extrato')); add(imp, btn('Secundário', 'Bancos', 'Banco'));
    return imp;
  }
  function abas(container) {
    for (const [rot, cont, alerta] of TABS) {
      const a = add(container, ABA.children.find(c => c.name === (rot === 'Mês' ? 'Estado=Ativa' : 'Estado=Inativa')).createInstance());
      a.name = 'Aba · ' + rot; setP(a, { 'Rótulo': rot, 'Mostrar contador': cont != null });
      if (cont != null) {
        const c = a.findOne(n => n.name === 'Contador');
        if (alerta) setP(c, { Tom: 'Alerta' });
        setP(c, { 'Valor': cont });
        if (alerta && A.mode === 'side') { c.fills = [P('estouro')]; c.findOne(n => n.type === 'TEXT').fills = [P('sobre-primaria')]; }
        else if (alerta) c.fills = [P('estouro', 0.16)];
      }
      if (A.mode === 'side') FILL(a);
    }
  }
  async function navegacao(gap) {
    const nav = AL('HORIZONTAL', { name: 'Navegação' }); nav.paddingTop = gap; nav.primaryAxisAlignItems = 'SPACE_BETWEEN'; nav.counterAxisAlignItems = 'MAX'; borda(nav, 'linha', { b: 1 });
    const tabs = add(nav, AL('HORIZONTAL', { name: 'Abas', itemSpacing: 40 })); tabs.counterAxisAlignItems = 'MAX'; abas(tabs);
    add(nav, await importar()); return nav;
  }
  async function gasto(o) {
    const g = AL('VERTICAL', { name: 'Gasto no mês', itemSpacing: 16 }); g.counterAxisAlignItems = o.align;
    add(g, await T('Gasto no mês', 'rotulo', o.rot, 'Rótulo'));
    const vr = add(g, AL(o.dir, { name: 'Valor', itemSpacing: o.dir === 'VERTICAL' ? 2 : 16 })); vr.counterAxisAlignItems = o.dir === 'VERTICAL' ? o.align : 'BASELINE';
    add(vr, await T('R$ 553,09', 'display', o.val, 'Gasto')); add(vr, await T('de R$ 1.800,00', 'sub', o.rot, 'Orçamento'));
    const b = add(g, figma.createFrame()); b.name = 'Consumo do orçamento · 31%'; b.resize(o.barW, 4); b.cornerRadius = 2; b.fills = [P(o.track, o.trackOp)];
    const u = add(b, figma.createRectangle()); u.name = 'Usado'; u.resize(Math.round(o.barW * 553.09 / 1800), 4); u.cornerRadius = 2; u.fills = [P(o.fill)];
    const s = add(g, AL('HORIZONTAL', { name: 'Saldo', itemSpacing: 8 })); s.counterAxisAlignItems = 'CENTER';
    add(s, await T('Sobram R$ 1.246,91', 'forte', o.ok, 'Sobra')); add(s, await T('·  fecha em 10 dias', 'corpo', o.rot, 'Fechamento'));
    const n = add(g, await T('Fora do gasto: R$ 1.100,00 aplicado no mês. O que voltar para a fatura é abatido.', 'legenda', o.rot, 'Fora do gasto'));
    if (o.notaW) { n.textAutoResize = 'HEIGHT'; n.resize(o.notaW, n.height); if (o.align === 'CENTER') n.textAlignHorizontal = 'CENTER'; }
    return g;
  }
  async function kpis(k, dir, o) {
    for (let i = 0; i < KPIS.length; i++) {
      const [r, v, d] = KPIS[i];
      if (i > 0) { const s = add(k, dir === 'HORIZONTAL' ? vline(o.sep, o.sepRole, o.sepOp) : hline(10, o.sepRole, o.sepOp)); if (dir === 'VERTICAL') FILL(s); }
      const ins = add(k, IND.createInstance()); ins.name = 'Indicador · ' + r; setP(ins, { 'Rótulo': r, 'Valor': v, 'Detalhe': d });
      if (o.grow) ins.layoutGrow = 1; if (dir === 'VERTICAL') FILL(ins);
    }
  }
  async function categorias(s) {
    FILL(add(s, CAB.createInstance()));
    const l = FILL(add(s, AL('VERTICAL', { name: 'Categorias', itemSpacing: 2 })));
    for (const [cat, gv, ov, pct, st] of CATS) {
      const r = FILL(add(l, LIN.children.find(c => c.name === 'Status=' + st).createInstance())); r.name = 'Categoria · ' + cat;
      setP(r, { 'Categoria': cat, 'Valores': gv + ' de ' + ov, 'Percentual': pct + '%' });
      const tr = r.findOne(n => n.name === 'Trilha'); tr.paddingRight = Math.round(tr.width * (1 - Math.min(pct, 100) / 100));
    }
    const lgd = FILL(add(s, AL('HORIZONTAL', { name: 'Legenda', itemSpacing: 24 }))); lgd.primaryAxisAlignItems = 'MAX'; lgd.counterAxisAlignItems = 'CENTER'; lgd.paddingTop = 4;
    for (const [st, r] of [['Dentro', 'dentro'], ['No limite', 'no limite'], ['Estourou', 'estourou']]) { const g = add(lgd, LEG.children.find(c => c.name === 'Status=' + st).createInstance()); setP(g, { 'Rótulo': r }); }
    add(lgd, await T('Trilha cheia = 100% do orçado', 'legenda', 'suave', 'Escala'));
  }
  async function queima(s, w, h) {
    const c = FILL(add(s, CAB.createInstance())); setP(c, { 'Título': 'Queima do mês', 'Detalhe': 'Ritmo ideal R$ 60,00 por dia' });
    const f = add(s, figma.createFrame()); f.name = 'Gráfico'; f.resize(w, h); f.fills = []; f.clipsContent = false;
    const top = 26, base = h - 4;
    const X = d => +(d / 29 * w).toFixed(1), Y = v => +(base - v / 1800 * (base - top)).toFixed(1);
    // Curva acumulada aproximada da captura original (não vem do banco).
    const pts = [[0, 0], [3, 40], [7, 95], [11, 150], [14, 190], [15, 320], [16, 470], [19, 553.09]].map(([d, v]) => [X(d), Y(v)]);
    const line = pts.map((p, i) => (i ? 'L' : 'M') + p[0] + ' ' + p[1]).join(' ');
    const hx = X(19), hy = Y(553.09);
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">`
      + `<path d="M0 ${Y(1800)} H${w}" fill="none" stroke="#000001" stroke-width="1"/>`
      + `<path d="M0 ${base} H${w}" fill="none" stroke="#000001" stroke-width="1"/>`
      + `<path d="M${hx} ${Y(1800)} V${base}" fill="none" stroke="#000001" stroke-width="1" stroke-dasharray="3 4"/>`
      + `<path d="M0 ${base} L${w} ${Y(1800)}" fill="none" stroke="#000002" stroke-width="1.5" stroke-dasharray="6 6"/>`
      + `<path d="${line} L${hx} ${base} L0 ${base} Z" fill="#000003"/>`
      + `<path d="${line}" fill="none" stroke="#000003" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`
      + `<circle cx="${hx}" cy="${hy}" r="5" fill="#000003" stroke="#000004" stroke-width="2"/></svg>`;
    const g = add(f, figma.createNodeFromSvg(svg)); g.name = 'Traçado'; g.fills = []; g.x = 0; g.y = 0;
    const map = { '000001': 'linha', '000002': 'destaque', '000003': 'ok', '000004': 'fundo' };
    const hx6 = c => [c.r, c.g, c.b].map(x => Math.round(x * 255).toString(16).padStart(2, '0')).join('');
    const nomes = ['Linha do orçamento', 'Linha de base', 'Marcador de hoje', 'Ritmo ideal', 'Área acumulada', 'Gasto acumulado', 'Ponto de hoje'];
    g.children.forEach((n, i) => {
      n.name = nomes[i] || n.name;
      if (n.fills && n.fills.length && n.fills[0].type === 'SOLID') { const r = map[hx6(n.fills[0].color)]; if (r) n.fills = [P(r)]; }
      if (n.strokes && n.strokes.length) { const r = map[hx6(n.strokes[0].color)]; if (r) n.strokes = [P(r)]; }
    });
    for (const n of g.children) if (n.fills.length && !n.strokes.length) { const p = JSON.parse(JSON.stringify(n.fills[0])); p.opacity = 0.14; n.fills = [p]; }
    const lo = add(f, await T('Orçamento R$ 1.800,00', 'legenda', 'suave', 'Rótulo · orçamento')); lo.x = 0; lo.y = Y(1800) - 22;
    const li = add(f, await T('ritmo ideal', 'legenda', 'suave', 'Rótulo · ritmo ideal')); li.x = X(23); li.y = Y(23 * 60) - 28;
    const ho = add(f, AL('VERTICAL', { name: 'Rótulo · hoje' }));
    add(ho, await T('Hoje, 08/12', 'legenda', 'suave', 'Data')); add(ho, await T('R$ 553,09', 'valorP', 'texto', 'Acumulado'));
    ho.x = hx + 14; ho.y = hy - 60;
    const d = FILL(add(s, AL('HORIZONTAL', { name: 'Datas' }))); d.primaryAxisAlignItems = 'SPACE_BETWEEN';
    for (const x of ['19/11', '26/11', '04/12', '11/12', '18/12']) add(d, await T(x, 'legenda', 'suave', x));
  }
  async function risco() {
    const z = AL('HORIZONTAL', { name: 'Zona de risco' }); z.primaryAxisAlignItems = 'SPACE_BETWEEN'; z.counterAxisAlignItems = 'CENTER'; z.paddingTop = 28; borda(z, 'linha', { t: 1 });
    const t = add(z, AL('VERTICAL', { name: 'Texto', itemSpacing: 4 }));
    add(t, await T('Zona de risco', 'forte', 'estouro', 'Título'));
    add(t, await T('Apagar Dez-26 remove o mês inteiro: os 14 lançamentos e o orçamento dele. Não há como desfazer.', 'legenda', 'suave', 'Aviso'));
    add(z, btn('Perigo', 'Apagar Dez-26', 'Lixeira')); return z;
  }
  const secao = (pai, nome, top) => { const s = FILL(add(pai, AL('VERTICAL', { name: nome, itemSpacing: 20 }))); s.paddingTop = top; return s; };

  // ---------- layouts
  let W;
  if (CFG.layout === 'agora') {
    W = AL('VERTICAL', { name: 'Mês · Ágora · Claro' }); W.fills = [P('fundo')]; W.paddingTop = 40; W.paddingBottom = 96; W.paddingLeft = W.paddingRight = 160;
    W.resize(1440, 100); W.counterAxisSizingMode = 'FIXED'; W.primaryAxisSizingMode = 'AUTO';
    const topo = FILL(add(W, AL('HORIZONTAL', { name: 'Topo' }))); topo.counterAxisAlignItems = 'CENTER';
    const tl = FILL(add(topo, AL('HORIZONTAL', { name: 'Período', itemSpacing: 12 }))); tl.counterAxisAlignItems = 'CENTER';
    add(tl, await seletor('texto', 'suave')); add(tl, btn('Secundário', 'Novo mês', 'Mais'));
    add(topo, await marca('texto'));
    const tr = FILL(add(topo, AL('HORIZONTAL', { name: 'Ações', itemSpacing: 4 }))); tr.counterAxisAlignItems = 'CENTER'; tr.primaryAxisAlignItems = 'MAX';
    add(tr, btn('Ícone', null, 'Imagem')); add(tr, btn('Ícone', null, 'Atualizar')); add(tr, await lancar()).paddingLeft = 12;
    FILL(add(W, await navegacao(36)));
    const hero = FILL(add(W, AL('VERTICAL', { name: 'Resumo' }))); hero.paddingTop = 80; hero.counterAxisAlignItems = 'CENTER';
    add(hero, await gasto({ align: 'CENTER', dir: 'VERTICAL', rot: 'suave', val: 'texto', ok: 'ok', track: 'linha', fill: 'ok', barW: 560, notaW: 560 }));
    const k = FILL(add(W, AL('HORIZONTAL', { name: 'Indicadores', itemSpacing: 32 }))); k.paddingTop = 64; k.counterAxisAlignItems = 'CENTER';
    await kpis(k, 'HORIZONTAL', { sep: 72, sepRole: 'linha', grow: true });
    await categorias(secao(W, 'Orçamento por categoria', 104));
    await queima(secao(W, 'Queima do mês', 104), 1120, 240);
    add(W, spacer(104)); FILL(add(W, await risco()));
  } else if (CFG.layout === 'oliveira') {
    W = AL('HORIZONTAL', { name: 'Mês · Oliveira · Claro' }); W.fills = [P('fundo')]; W.resize(1440, 100); W.primaryAxisSizingMode = 'FIXED'; W.counterAxisSizingMode = 'AUTO';
    const pn = add(W, AL('VERTICAL', { name: 'Painel' })); pn.fills = [P('painel')]; pn.paddingTop = 40; pn.paddingBottom = 48; pn.paddingLeft = pn.paddingRight = 48;
    pn.resize(400, 100); pn.primaryAxisSizingMode = 'AUTO'; pn.counterAxisSizingMode = 'FIXED'; pn.layoutSizingVertical = 'FILL';
    add(pn, await marca('sobre-painel')); add(pn, spacer(40));
    const per = FILL(add(pn, AL('VERTICAL', { name: 'Período', itemSpacing: 6 })));
    add(per, await seletor('sobre-painel', 'sobre-painel-suave')); add(per, btn('Secundário', 'Novo mês', 'Mais', 'sobre-painel-suave'));
    add(pn, spacer(32));
    abas(FILL(add(pn, AL('VERTICAL', { name: 'Navegação', itemSpacing: 2 }))));
    add(pn, spacer(40)); FILL(add(pn, hline(10, 'sobre-painel', 0.2))); add(pn, spacer(40));
    FILL(add(pn, await gasto({ align: 'MIN', dir: 'VERTICAL', rot: 'sobre-painel-suave', val: 'sobre-painel', ok: 'sobre-painel', track: 'sobre-painel', trackOp: 0.2, fill: 'destaque', barW: 304, notaW: 304 })));
    add(pn, spacer(40));
    await kpis(FILL(add(pn, AL('VERTICAL', { name: 'Indicadores', itemSpacing: 20 }))), 'VERTICAL', { sepRole: 'sobre-painel', sepOp: 0.2 });
    const mn = add(W, AL('VERTICAL', { name: 'Análise' })); mn.layoutGrow = 1; mn.paddingTop = 40; mn.paddingBottom = 96; mn.paddingLeft = mn.paddingRight = 80;
    const ac = FILL(add(mn, AL('HORIZONTAL', { name: 'Ações', itemSpacing: 4 }))); ac.primaryAxisAlignItems = 'MAX'; ac.counterAxisAlignItems = 'CENTER';
    add(ac, btn('Secundário', 'Prints', 'Câmera')); add(ac, btn('Secundário', 'Extrato', 'Extrato')); add(ac, btn('Secundário', 'Bancos', 'Banco'));
    add(ac, btn('Ícone', null, 'Imagem')); add(ac, btn('Ícone', null, 'Atualizar')); add(ac, await lancar()).paddingLeft = 12;
    await categorias(secao(mn, 'Orçamento por categoria', 64));
    await queima(secao(mn, 'Queima do mês', 96), 880, 280);
    add(mn, spacer(96)); FILL(add(mn, await risco()));
  } else {
    W = AL('VERTICAL', { name: 'Mês · Noite Egeia · Claro' }); W.fills = [P('fundo')]; W.paddingTop = 40; W.paddingBottom = 96; W.paddingLeft = W.paddingRight = 120;
    W.resize(1440, 100); W.counterAxisSizingMode = 'FIXED'; W.primaryAxisSizingMode = 'AUTO';
    const topo = FILL(add(W, AL('HORIZONTAL', { name: 'Topo' }))); topo.counterAxisAlignItems = 'CENTER'; topo.primaryAxisAlignItems = 'SPACE_BETWEEN';
    const tl = add(topo, AL('HORIZONTAL', { name: 'Contexto', itemSpacing: 20 })); tl.counterAxisAlignItems = 'CENTER';
    add(tl, await marca('texto')); add(tl, vline(24, 'linha')); add(tl, await seletor('texto', 'suave')); add(tl, btn('Secundário', 'Novo mês', 'Mais'));
    const tr = add(topo, AL('HORIZONTAL', { name: 'Ações', itemSpacing: 4 })); tr.counterAxisAlignItems = 'CENTER';
    add(tr, btn('Ícone', null, 'Imagem')); add(tr, btn('Ícone', null, 'Atualizar')); add(tr, await lancar()).paddingLeft = 12;
    FILL(add(W, await navegacao(32)));
    const duo = FILL(add(W, AL('HORIZONTAL', { name: 'Resumo e queima', itemSpacing: 72 }))); duo.paddingTop = 72;
    const esq = add(duo, AL('VERTICAL', { name: 'Resumo', itemSpacing: 48 })); esq.resize(500, 100); esq.counterAxisSizingMode = 'FIXED'; esq.primaryAxisSizingMode = 'AUTO';
    FILL(add(esq, await gasto({ align: 'MIN', dir: 'VERTICAL', rot: 'suave', val: 'texto', ok: 'ok', track: 'linha', fill: 'destaque', barW: 500, notaW: 500 })));
    const k = FILL(add(esq, AL('HORIZONTAL', { name: 'Indicadores', itemSpacing: 28 }))); k.counterAxisAlignItems = 'CENTER';
    await kpis(k, 'HORIZONTAL', { sep: 64, sepRole: 'linha', grow: true });
    const dir = add(duo, AL('VERTICAL', { name: 'Queima do mês', itemSpacing: 20 })); dir.layoutGrow = 1;
    await queima(dir, 1200 - 500 - 72, 300);
    await categorias(secao(W, 'Orçamento por categoria', 104));
    add(W, spacer(96)); FILL(add(W, await risco()));
  }
  W.x = 0; W.y = 0;

  // ---------- versão escura: clone religado à coleção escura
  const D = W.clone(); D.name = W.name.replace('Claro', 'Escuro'); D.x = W.width + 160; D.y = 0;
  const troca = {}; for (const k of Object.keys(V)) troca[V[k].id] = VD[k];
  for (const n of [D, ...D.findAll(() => true)]) {
    for (const prop of ['fills', 'strokes']) {
      if (!(prop in n)) continue;
      const arr = n[prop];
      if (!Array.isArray(arr) || !arr.length) continue;
      let mudou = false;
      const novo = arr.map(p => {
        const id = p.boundVariables && p.boundVariables.color && p.boundVariables.color.id;
        if (!id || !troca[id]) return p;
        mudou = true;
        const q = JSON.parse(JSON.stringify(figma.variables.setBoundVariableForPaint({ type: 'SOLID', color: p.color }, 'color', troca[id])));
        q.opacity = p.opacity == null ? 1 : p.opacity; return q;
      });
      if (mudou) n[prop] = novo;
    }
  }

  // ---------- rótulo da página e quadro de componentes
  const info = await T(CFG.page + '  ·  ' + CFG.nota, 'legenda', 'suave', 'Sobre esta variação'); info.x = 0; info.y = -48;
  board.x = 2 * (W.width + 160); board.y = 0;
  figma.viewport.scrollAndZoomIntoView([W, D]);
  return { claro: W.id, escuro: D.id };
}

async function main() {
  const resultado = {};
  for (let i = 0; i < TEMAS.length; i++) {
    const CFG = TEMAS[i];
    let pagina = figma.root.children.find(p => p.name === CFG.page);
    if (!pagina) {
      const vazia = figma.root.children.find(p => /^Page \d+$/.test(p.name));
      if (vazia) { pagina = vazia; pagina.name = CFG.page; }
      else { pagina = figma.createPage(); pagina.name = CFG.page; }
    }
    resultado[CFG.page] = await construir(CFG, pagina);
  }
  await figma.setCurrentPageAsync(figma.root.children.find(p => p.name === TEMAS[0].page));
  return resultado;
}

await main();
