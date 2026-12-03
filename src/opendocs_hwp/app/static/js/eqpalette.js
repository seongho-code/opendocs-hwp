// The palette of the 수식 dialog (한글's 수식 팔레트): groups of templates. An item is [label, text, title]; the text is
// inserted at the caret, "|" marks where the caret goes (empty `{}` are the blanks to fill, Tab jumps to the next one).
// The command spellings are those of Hancom's public equation document (see eqlayout.js); tests parse every item.

export const GROUPS = [
  ['structures', '구조', [
    ['분수', '{|} over {}', 'OVER 분수'], ['선 없는 분수', '{|} atop {}', 'ATOP'], ['제곱근', 'sqrt {|}', 'SQRT'],
    ['n제곱근', 'root {|} of {}', 'ROOT .. OF'], ['위 첨자', '^{|}', '^ (SUP)'], ['아래 첨자', '_{|}', '_ (SUB)'],
    ['아래·위 첨자', '_{|} ^{}', '_ ^'], ['왼쪽 아래 첨자', '{|} lsub {}', 'LSUB'], ['왼쪽 위 첨자', '{|} lsup {}', 'LSUP'],
    ['조합', '{|} choose {}', 'CHOOSE'], ['이항', 'binom {|} {}', 'BINOM'], ['경우', 'cases {|x # y}', 'CASES'],
    ['위 세로 쌓기', 'pile {|a # b}', 'PILE'], ['왼쪽 쌓기', 'lpile {|a # b}', 'LPILE'], ['오른쪽 쌓기', 'rpile {|a # b}', 'RPILE'],
    ['등호 맞춤', 'eqalign {|a &= b # c &= d}', 'EQALIGN'], ['위 괄호 묶음', 'overbrace {|} ^{}', 'OVERBRACE [추정]'],
    ['아래 괄호 묶음', 'underbrace {|} _{}', 'UNDERBRACE [추정]'], ['관계 화살표', 'rel {->} {|} {}', 'REL'],
    ['줄 바꿈', ' # ', '#'], ['사이 띄개', '~', '~ 빈칸'], ['1/4 빈칸', '`', '` 1/4 빈칸'], ['묶음', '{|}', '{ }'],
    ['글자 그대로', '"|"', '" " 낱말 묶음'], ['색', 'color {0,0,255} {|}', 'COLOR {R,G,B}'], ['로만체', 'rm ', 'RM'],
    ['이탤릭체', 'it ', 'IT'], ['굵게', 'bold ', 'BOLD'], ['부정', 'not ', 'NOT'],
  ]],
  ['brackets', '괄호', [
    ['( )', 'left ( {|} right )', 'LEFT ( RIGHT )'], ['[ ]', 'left [ {|} right ]', 'LEFT [ RIGHT ]'],
    ['{ }', 'left lbrace {|} right rbrace', 'LEFT lbrace RIGHT rbrace'], ['| |', 'left | {|} right |', 'LEFT | RIGHT |'],
    ['‖ ‖', 'left ldline {|} right rdline', 'ldline rdline'], ['⌈ ⌉', 'left lceil {|} right rceil', 'lceil rceil'],
    ['⌊ ⌋', 'left lfloor {|} right rfloor', 'lfloor rfloor'], ['〈 〉', 'left langle {|} right rangle', 'langle rangle'],
    ['( 만', 'left ( {|} right none', '오른쪽 없음'], [') 만', 'left none {|} right )', '왼쪽 없음'],
    ['큰 (', 'bigg ( ', 'BIGG'], ['큰 )', 'bigg ) ', 'BIGG'], ['큰 /', 'bigg / ', 'BIGG'], ['큰 |', 'bigg | ', 'BIGG'],
  ]],
  ['operators', '연산자', [
    ['합', 'sum _{k=1} ^{|n}', 'SUM'], ['곱', 'prod _{k=1} ^{|n}', 'PROD'], ['쌍대곱', 'coprod _{|} ^{}', 'COPROD'],
    ['적분', 'int _{|a} ^{b}', 'INT'], ['선적분', 'oint _{|C}', 'OINT'], ['이중적분', 'dint _{|D}', 'DINT'],
    ['삼중적분', 'tint _{|V}', 'TINT'], ['이중 선적분', 'odint _{|}', 'ODINT'], ['삼중 선적분', 'otint _{|}', 'OTINT'],
    ['적분 from..to', 'int from {|a} to {b}', 'INT FROM TO'], ['극한', 'lim _{|x -> 0}', 'LIM'], ['Lim', 'Lim _{|n -> inf}', 'Lim'],
    ['합집합', 'union _{|}', 'UNION'], ['교집합', 'inter _{|}', 'INTER'], ['작은 합집합', 'smallunion ', 'SMALLUNION'],
    ['작은 교집합', 'smallinter ', 'SMALLINTER'],
    ['×', ' times ', 'TIMES'], ['÷', ' div ', 'DIV'], ['±', ' pm ', 'PLUSMINUS'], ['∓', ' mp ', 'MINUSPLUS'], ['·', ' cdot ', 'CDOT'],
    ['∘', ' circ ', 'CIRC'], ['⊕', ' oplus ', 'OPLUS'], ['⊗', ' otimes ', 'OTIMES'], ['∩', ' cap ', 'CAP'], ['∪', ' cup ', 'CUP'],
    ['∧', ' wedge ', 'WEDGE'], ['∨', ' vee ', 'VEE'], ['∞', 'inf ', 'INF'], ['∂', 'partial ', 'PARTIAL'], ['∇', 'nabla ', 'NABLA'],
    ['∀', 'forall ', 'FORALL'], ['∃', 'exist ', 'EXIST'], ['∅', 'emptyset ', 'EMPTYSET'], ['∴', 'therefore ', 'THEREFORE'],
    ['′', "'", '프라임'], ['sin', 'sin ', 'sin'], ['cos', 'cos ', 'cos'], ['tan', 'tan ', 'tan'], ['log', 'log ', 'log'],
    ['ln', 'ln ', 'ln'], ['exp', 'exp ', 'exp'], ['det', 'det ', 'det'], ['max', 'max _{|} ', 'max'], ['min', 'min _{|} ', 'min'],
  ]],
  ['relations', '관계', [
    ['≤', ' LEQ ', 'LEQ'], ['≥', ' GEQ ', 'GEQ'], ['≠', ' NEQ ', 'NEQ'], ['≈', ' APPROX ', 'APPROX'], ['≡', ' EQUIV ', 'EQUIV'],
    ['∼', ' SIM ', 'SIM'], ['≃', ' SIMEQ ', 'SIMEQ'], ['≅', ' CONG ', 'CONG'], ['∝', ' PROPTO ', 'PROPTO'], ['≪', ' << ', '<<'],
    ['≫', ' >> ', '>>'], ['⊂', ' SUBSET ', 'SUBSET'], ['⊃', ' SUPSET ', 'SUPSET'], ['⊆', ' SUBSETEQ ', 'SUBSETEQ'],
    ['⊇', ' SUPSETEQ ', 'SUPSETEQ'], ['∈', ' IN ', 'IN'], ['∋', ' OWNS ', 'OWNS'], ['∉', ' notin ', 'notin'],
    ['≺', ' PREC ', 'PREC'], ['≻', ' SUCC ', 'SUCC'], ['⊥', ' perp ', 'perp'], ['∥', ' parallel ', 'parallel'],
    ['⊢', ' vdash ', 'VDASH'], ['≐', ' DOTEQ ', 'DOTEQ'],
  ]],
  ['arrows', '화살표', [
    ['←', ' larrow ', 'larrow'], ['→', ' rarrow ', 'rarrow'], ['↑', ' uparrow ', 'uparrow'], ['↓', ' downarrow ', 'downarrow'],
    ['↔', ' lrarrow ', 'lrarrow'], ['↕', ' udarrow ', 'udarrow'], ['⇐', ' LARROW ', 'LARROW'], ['⇒', ' RARROW ', 'RARROW'],
    ['⇑', ' UPARROW ', 'UPARROW'], ['⇓', ' DOWNARROW ', 'DOWNARROW'], ['⇔', ' LRARROW ', 'LRARROW'], ['⇕', ' UDARROW ', 'UDARROW'],
    ['↖', ' nwarrow ', 'nwarrow'], ['↗', ' nearrow ', 'nearrow'], ['↙', ' swarrow ', 'swarrow'], ['↘', ' searrow ', 'searrow'],
    ['↦', ' mapsto ', 'mapsto'], ['↩', ' hookleft ', 'hookleft'], ['↪', ' hookright ', 'hookright'], ['->', ' -> ', '->'],
    ['<-', ' <- ', '<-'], ['<->', ' <-> ', '<->'],
  ]],
  ['greek', '그리스', [
    ...'alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega'
      .split(' ').map((n, i) => ['αβγδεζηθικλμνξοπρστυφχψω'[i], `${n} `, n]),
    ['ϑ', 'vartheta ', 'vartheta'], ['ϖ', 'varpi ', 'varpi'], ['ς', 'varsigma ', 'varsigma'], ['ϒ', 'varupsilon ', 'varupsilon'],
    ['ϕ', 'varphi ', 'varphi'], ['ϵ', 'varepsilon ', 'varepsilon'],
    ...'Alpha Beta Gamma Delta Epsilon Zeta Eta Theta Iota Kappa Lambda Mu Nu Xi Omicron Pi Rho Sigma Tau Upsilon Phi Chi Psi Omega'
      .split(' ').map((n, i) => ['ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ'[i], `${n} `, n]),
  ]],
  ['accents', '장식', [
    ['hat', 'hat {|}', 'HAT'], ['check', 'check {|}', 'CHECK'], ['tilde', 'tilde {|}', 'TILDE'], ['acute', 'acute {|}', 'ACUTE'],
    ['grave', 'grave {|}', 'GRAVE'], ['dot', 'dot {|}', 'DOT'], ['ddot', 'ddot {|}', 'DDOT'], ['bar', 'bar {|}', 'BAR'],
    ['vec', 'vec {|}', 'VEC'], ['dyad', 'dyad {|}', 'DYAD'], ['arch', 'arch {|}', 'ARCH'], ['under', 'under {|}', 'UNDER'],
  ]],
  ['matrices', '행렬', [
    ['행렬', 'matrix {|a & b # c & d}', 'MATRIX'], ['( ) 행렬', 'pmatrix {|a & b # c & d}', 'PMATRIX'],
    ['[ ] 행렬', 'bmatrix {|a & b # c & d}', 'BMATRIX'], ['| | 행렬', 'dmatrix {|a & b # c & d}', 'DMATRIX'],
    ['3x3', 'pmatrix {|a & b & c # d & e & f # g & h & i}', '3x3'], ['열 단위', 'matrix {col {|a # b} lcol {c # d}}', 'COL LCOL RCOL [추정]'],
    ['사다리', 'ladder {|2&12&28#2&6&14#3&7&}', 'LADDER'], ['2진 변환', 'sladder {|2&12&#2&6&0#2&3&0#1&1&}', 'SLADDER'],
    ['나눗셈', 'longdiv {|6}{422}{2532#24#13#12#12#12#0}', 'LONGDIV'],
  ]],
];

export const ALL_ITEMS = GROUPS.flatMap(g => g[2].map(i => ({ group: g[0], label: i[0], text: i[1], title: i[2] })));
