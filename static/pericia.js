// Monta o laudo da perícia a partir do JSON de /api/pericia.
// Todo conteúdo vindo do arquivo entra como texto (textContent), nunca como HTML.

function el(tag, classe, texto) {
  const no = document.createElement(tag);
  if (classe) no.className = classe;
  if (texto !== undefined && texto !== null) no.textContent = texto;
  return no;
}

const NIVEIS = { alerta: "Alerta", atencao: "Atenção", info: "Informação" };
const HASHES = new Set(["MD5", "SHA-1", "SHA-256", "SHA-256 do trecho"]);
const MAIOR_LADO = 4000; // imagens maiores são reduzidas para a ELA não travar o navegador

function listaCampos(itens) {
  const dl = el("dl", "campos");
  for (const [rotulo, valor] of Object.entries(itens)) {
    dl.append(el("dt", null, rotulo));
    dl.append(el("dd", HASHES.has(rotulo) ? "mono" : null, String(valor)));
  }
  return dl;
}

function montarTabela(bloco) {
  const caixa = el("div", "tabela-rolavel");
  const tabela = el("table");
  const cabeca = el("tr");
  bloco.colunas.forEach((c) => cabeca.append(el("th", null, c)));
  tabela.appendChild(el("thead")).append(cabeca);
  const corpo = tabela.appendChild(el("tbody"));
  for (const linha of bloco.linhas) {
    const tr = el("tr");
    linha.forEach((v) => tr.append(el("td", null, v === null ? "" : String(v))));
    corpo.append(tr);
  }
  caixa.append(tabela);
  return caixa;
}

function arquivoDeBase64(item) {
  const binario = atob(item.base64);
  const bytes = new Uint8Array(binario.length);
  for (let i = 0; i < binario.length; i++) bytes[i] = binario.charCodeAt(i);
  return new File([bytes], item.arquivo || item.nome.split("/").pop(), { type: item.mime });
}

function baixarItem(item) {
  // Um Blob evita o limite de tamanho dos links data: e funciona para trechos de vários megabytes
  const arquivo = arquivoDeBase64(item);
  const url = URL.createObjectURL(arquivo);
  const link = el("a");
  link.href = url;
  link.download = arquivo.name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

function acoesDoItem(item, aoPericiar, rotuloPericiar) {
  const acoes = el("div", "acoes-imagem nao-imprimir");
  if (item.base64) {
    const baixar = el("button", "botao-secundario", "Baixar");
    baixar.addEventListener("click", () => baixarItem(item));
    acoes.append(baixar);
  }
  if (item.periciavel && aoPericiar) {
    const botao = el("button", "botao-secundario", rotuloPericiar);
    botao.addEventListener("click", () => aoPericiar(arquivoDeBase64(item), item.cartao || "imagem"));
    acoes.append(botao);
  }
  return acoes;
}

function montarImagens(bloco, aoPericiar) {
  const grade = el("div", "imagens-embutidas");
  for (const item of bloco.itens) {
    const figura = el("figure", "imagem-embutida");
    if (item.base64 && !item.sem_previa) {
      const img = el("img");
      img.src = `data:${item.mime};base64,${item.base64}`;
      img.alt = item.nome;
      img.loading = "lazy";
      figura.append(img);
    }
    figura.append(el("figcaption", null, item.nome));
    if (item.campos) figura.append(listaCampos(item.campos));
    const acoes = acoesDoItem(item, aoPericiar, "Periciar esta imagem");
    if (acoes.children.length) figura.append(acoes);
    grade.append(figura);
  }
  return grade;
}

function montarArquivos(bloco, aoPericiar) {
  const lista = el("div", "arquivos-extraidos");
  for (const item of bloco.itens) {
    const caixa = el("div", "arquivo-extraido");
    caixa.append(el("div", "arquivo-nome", item.nome));
    if (item.campos) caixa.append(listaCampos(item.campos));
    const acoes = acoesDoItem(item, aoPericiar, "Periciar este arquivo");
    if (acoes.children.length) caixa.append(acoes);
    lista.append(caixa);
  }
  return lista;
}

function montarBloco(bloco, aoPericiar) {
  const caixa = el("div", "bloco");
  if (bloco.titulo) caixa.append(el("h3", "bloco-titulo", bloco.titulo));
  if (bloco.tipo === "campos") caixa.append(listaCampos(bloco.itens));
  else if (bloco.tipo === "tabela") {
    caixa.append(montarTabela(bloco));
    if (bloco.total > bloco.linhas.length) {
      caixa.append(el("p", "nota", `Mostrando ${bloco.linhas.length} de ${bloco.total} linhas. O JSON do laudo tem o mesmo limite.`));
    }
    if (bloco.nota) caixa.append(el("p", "nota", bloco.nota));
  } else if (bloco.tipo === "texto") {
    caixa.append(el("pre", null, bloco.conteudo));
    if (bloco.cortado) caixa.append(el("p", "nota", "Texto cortado: o conteúdo é maior do que o exibido."));
  } else if (bloco.tipo === "imagens") caixa.append(montarImagens(bloco, aoPericiar));
  else if (bloco.tipo === "arquivos") caixa.append(montarArquivos(bloco, aoPericiar));
  else if (bloco.tipo === "nota") caixa.append(el("p", "nota", bloco.conteudo));
  return caixa;
}

function montarAlertas(alertas) {
  const painel = el("section", "painel-grafico");
  painel.append(el("h2", null, "Resumo dos achados"));
  if (!alertas.length) {
    painel.append(el("p", null, "Nenhum dos sinais verificados apareceu neste arquivo."));
    painel.append(el("p", "nota", "Isso não prova que o arquivo é autêntico: quer dizer só que as verificações desta ferramenta não encontraram vestígios. Uma adulteração bem-feita pode não deixar nenhum."));
    return painel;
  }
  const conta = (n) => alertas.filter((a) => a.nivel === n).length;
  const partes = Object.keys(NIVEIS).filter(conta).map((n) => `${conta(n)} ${NIVEIS[n].toLowerCase()}${conta(n) > 1 && n !== "atencao" ? "s" : ""}`);
  painel.append(el("p", "contagem-alertas", partes.join(" · ")));
  const lista = el("ul", "alertas");
  for (const a of alertas) {
    const item = el("li", `alerta alerta-${a.nivel}`);
    item.append(el("span", "alerta-nivel", NIVEIS[a.nivel]), el("span", "alerta-titulo", a.titulo), el("p", "alerta-detalhe", a.detalhe));
    lista.append(item);
  }
  painel.append(lista);
  painel.append(el("p", "nota", "Cada achado é um indício a ser conferido com os demais, não uma prova isolada."));
  return painel;
}

// ---------- Imagem: original, ELA e bit menos significativo ----------

async function carregarBitmap(origem) {
  if (window.createImageBitmap) return createImageBitmap(origem);
  return new Promise((ok, erro) => {
    const img = new Image();
    img.onload = () => ok(img);
    img.onerror = erro;
    img.src = URL.createObjectURL(origem);
  });
}

function telaCom(bitmap, largura, altura) {
  const tela = document.createElement("canvas");
  tela.width = largura;
  tela.height = altura;
  const ctx = tela.getContext("2d", { willReadFrequently: true });
  ctx.fillStyle = "#fff"; // transparência vira branco, igual nas duas imagens comparadas
  ctx.fillRect(0, 0, largura, altura);
  ctx.drawImage(bitmap, 0, 0, largura, altura);
  return tela;
}

async function calcularEla(base, qualidade, amplificacao, destino) {
  const { width: w, height: h } = base;
  const blob = await new Promise((ok) => base.toBlob(ok, "image/jpeg", qualidade / 100));
  const recomprimida = telaCom(await carregarBitmap(blob), w, h);
  const a = base.getContext("2d").getImageData(0, 0, w, h).data;
  const b = recomprimida.getContext("2d").getImageData(0, 0, w, h).data;
  const saida = new ImageData(w, h);
  const erro = new Uint8ClampedArray(w * h); // diferença média dos três canais, sem amplificar
  for (let i = 0, p = 0; i < a.length; i += 4, p++) {
    const dr = Math.abs(a[i] - b[i]);
    const dg = Math.abs(a[i + 1] - b[i + 1]);
    const db = Math.abs(a[i + 2] - b[i + 2]);
    saida.data[i] = Math.min(255, dr * amplificacao);
    saida.data[i + 1] = Math.min(255, dg * amplificacao);
    saida.data[i + 2] = Math.min(255, db * amplificacao);
    saida.data[i + 3] = 255;
    erro[p] = (dr + dg + db) / 3;
  }
  destino.width = w;
  destino.height = h;
  destino.getContext("2d").putImageData(saida, 0, 0);
  return erro;
}

// Planos de bits: "baixos:N" mostra os N bits menos significativos juntos (escalados para 0–255);
// "bit:N" mostra só o bit N. Uma imagem escondida em 2 bits aparece com os tons certos em "baixos:2".
const PLANOS = [
  ["baixos:1", "só o bit 0 (menos significativo)"], ["baixos:2", "bits 0 e 1 juntos"], ["baixos:3", "bits 0 a 2 juntos"],
  ["baixos:4", "bits 0 a 3 juntos"], ["bit:1", "só o bit 1"], ["bit:2", "só o bit 2"], ["bit:3", "só o bit 3"],
  ["bit:4", "só o bit 4"], ["bit:5", "só o bit 5"], ["bit:6", "só o bit 6"], ["bit:7", "só o bit 7 (mais significativo)"],
];

function calcularPlano(base, destino, plano, canais) {
  const { width: w, height: h } = base;
  const a = base.getContext("2d").getImageData(0, 0, w, h).data;
  const saida = new ImageData(w, h);
  const [tipo, n] = plano.split(":");
  const quantidade = +n;
  const mascara = tipo === "baixos" ? (1 << quantidade) - 1 : 1;
  const deslocamento = tipo === "baixos" ? 0 : quantidade;
  const escala = 255 / mascara;
  const extrair = (v) => Math.round(((v >> deslocamento) & mascara) * escala);
  const ativos = canais.filter((c) => c.ligado).length;
  for (let i = 0; i < a.length; i += 4) {
    if (ativos === 1) {
      // Um canal só: em tons de cinza, que é como a imagem escondida costuma ter sido guardada
      const k = canais.findIndex((c) => c.ligado);
      saida.data[i] = saida.data[i + 1] = saida.data[i + 2] = extrair(a[i + k]);
    } else {
      saida.data[i] = canais[0].ligado ? extrair(a[i]) : 0;
      saida.data[i + 1] = canais[1].ligado ? extrair(a[i + 1]) : 0;
      saida.data[i + 2] = canais[2].ligado ? extrair(a[i + 2]) : 0;
    }
    saida.data[i + 3] = 255;
  }
  destino.width = w;
  destino.height = h;
  destino.getContext("2d").putImageData(saida, 0, 0);
}

function controle(rotulo, min, max, valor) {
  const caixa = el("label", null, rotulo);
  const entrada = el("input");
  Object.assign(entrada, { type: "range", min, max, value: valor });
  const mostrador = el("output", null, valor);
  entrada.addEventListener("input", () => { mostrador.textContent = entrada.value; });
  caixa.append(entrada, mostrador);
  return { caixa, entrada };
}

function seletor(rotulo, opcoes, valor) {
  const caixa = el("label", null, rotulo);
  const entrada = el("select");
  for (const [v, texto] of opcoes) {
    const opcao = el("option", null, texto);
    opcao.value = v;
    entrada.append(opcao);
  }
  entrada.value = valor;
  caixa.append(entrada);
  return { caixa, entrada };
}

function caixasDeCanal() {
  const caixa = el("span", "canais", "Canais:");
  const canais = [["R", "vermelho"], ["G", "verde"], ["B", "azul"]].map(([sigla, nome]) => {
    const rotulo = el("label");
    const entrada = el("input");
    Object.assign(entrada, { type: "checkbox", checked: true });
    rotulo.append(entrada, ` ${sigla}`);
    rotulo.title = nome;
    caixa.append(rotulo);
    return { entrada, get ligado() { return entrada.checked; } };
  });
  return { caixa, canais };
}

function nomeSemExtensao(nome) {
  return nome.replace(/\.[^.]+$/, "") || "imagem";
}

// ---------- Estatística da ELA por blocos ----------

// Divide o mapa de erro em blocos, compara cada bloco com a mediana da imagem (com a dispersão robusta MAD)
// e agrupa os blocos fora do padrão em regiões contíguas. `k` é a sensibilidade: quantas dispersões acima
// ou abaixo da mediana um bloco precisa estar para ser destacado.
function analisarBlocos(erro, w, h, k) {
  const lado = Math.max(8, Math.round(Math.max(w, h) / 48 / 8) * 8);
  const nx = Math.ceil(w / lado);
  const ny = Math.ceil(h / lado);
  const medias = new Float32Array(nx * ny);
  for (let by = 0; by < ny; by++) {
    for (let bx = 0; bx < nx; bx++) {
      let soma = 0;
      let n = 0;
      const yFim = Math.min(h, (by + 1) * lado);
      const xFim = Math.min(w, (bx + 1) * lado);
      for (let y = by * lado; y < yFim; y++) {
        for (let x = bx * lado; x < xFim; x++) {
          soma += erro[y * w + x];
          n++;
        }
      }
      medias[by * nx + bx] = n ? soma / n : 0;
    }
  }
  const ordenado = Array.from(medias).sort((a, b) => a - b);
  const mediana = ordenado[Math.floor(ordenado.length / 2)] || 0;
  const desvios = ordenado.map((v) => Math.abs(v - mediana)).sort((a, b) => a - b);
  const mad = Math.max(0.5, desvios[Math.floor(desvios.length / 2)] * 1.4826);
  const limiarAlto = mediana + k * mad;
  const limiarBaixo = mediana - k * mad;
  const classes = new Int8Array(nx * ny);
  for (let i = 0; i < medias.length; i++) {
    if (medias[i] > limiarAlto) classes[i] = 1;
    else if (mediana > 1.5 && medias[i] < limiarBaixo) classes[i] = -1;
  }
  // Regiões: blocos vizinhos (4 direções) com a mesma classe
  const visto = new Uint8Array(nx * ny);
  const regioes = [];
  for (let inicio = 0; inicio < classes.length; inicio++) {
    if (!classes[inicio] || visto[inicio]) continue;
    const classe = classes[inicio];
    const fila = [inicio];
    visto[inicio] = 1;
    const r = { classe, x0: nx, y0: ny, x1: -1, y1: -1, blocos: 0, soma: 0 };
    while (fila.length) {
      const i = fila.pop();
      const bx = i % nx;
      const by = (i - bx) / nx;
      r.blocos++;
      r.soma += medias[i];
      r.x0 = Math.min(r.x0, bx); r.y0 = Math.min(r.y0, by); r.x1 = Math.max(r.x1, bx); r.y1 = Math.max(r.y1, by);
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        const vx = bx + dx;
        const vy = by + dy;
        if (vx < 0 || vy < 0 || vx >= nx || vy >= ny) continue;
        const j = vy * nx + vx;
        if (!visto[j] && classes[j] === classe) { visto[j] = 1; fila.push(j); }
      }
    }
    r.media = r.soma / r.blocos;
    regioes.push(r);
  }
  regioes.sort((a, b) => b.blocos - a.blocos || b.media - a.media);
  const destacados = classes.reduce((n, c) => n + (c !== 0), 0);
  return { lado, nx, ny, medias, mediana, mad, classes, regioes, destacados, total: nx * ny };
}

function desenharBlocos(destino, analise, w, h) {
  destino.width = w;
  destino.height = h;
  const ctx = destino.getContext("2d");
  ctx.clearRect(0, 0, w, h);
  const { lado, nx, classes, regioes } = analise;
  for (let i = 0; i < classes.length; i++) {
    if (!classes[i]) continue;
    const bx = i % nx;
    const by = (i - bx) / nx;
    ctx.fillStyle = classes[i] > 0 ? "rgba(255, 60, 40, 0.28)" : "rgba(60, 140, 255, 0.28)";
    ctx.fillRect(bx * lado, by * lado, lado, lado);
  }
  ctx.lineWidth = Math.max(1, Math.round(Math.max(w, h) / 600));
  ctx.font = `${Math.max(11, Math.round(Math.max(w, h) / 70))}px system-ui, sans-serif`;
  ctx.textBaseline = "top";
  regioes.slice(0, 12).forEach((r, k) => {
    const x = r.x0 * lado;
    const y = r.y0 * lado;
    const largura = Math.min(w, (r.x1 + 1) * lado) - x;
    const altura = Math.min(h, (r.y1 + 1) * lado) - y;
    ctx.strokeStyle = r.classe > 0 ? "#ff3c28" : "#3c8cff";
    ctx.strokeRect(x + 0.5, y + 0.5, largura - 1, altura - 1);
    const etiqueta = String(k + 1);
    const medida = ctx.measureText(etiqueta);
    const alturaTexto = parseInt(ctx.font, 10) + 4;
    ctx.fillStyle = ctx.strokeStyle;
    ctx.fillRect(x, y, medida.width + 8, alturaTexto);
    ctx.fillStyle = "#fff";
    ctx.fillText(etiqueta, x + 4, y + 2);
  });
}

const LEITURA_REGIOES = "Como ler: a região destacada é estatística, não prova. Erro maior é esperado em bordas nítidas, texto e áreas de muito detalhe; erro menor, em céu, paredes e fundos lisos. O que interessa é uma região cujo erro não combina com o que está nela na imagem original (por exemplo, um rosto ou objeto mais claro que outros do mesmo tipo, ou uma área lisa com textura de ruído). Confira cada número no visor, com zoom, e compare com a original.";
const SEM_REGIOES = "Nenhum bloco se destacou do resto da imagem com esta sensibilidade. Isso não exclui edição: um ajuste global, uma imagem regravada muitas vezes ou um remendo bem recomprimido ficam uniformes na ELA.";

// Resumo e tabela das regiões, em dados: a tela e o documento Word usam a mesma fonte
function dadosDeRegioes(analise, fator, k) {
  const escala = (v) => Math.round(v / fator);
  const resumo = `Blocos de ${escala(analise.lado)} × ${escala(analise.lado)} px na imagem original; erro mediano ${analise.mediana.toFixed(1)}, dispersão ${analise.mad.toFixed(1)}; `
    + `${analise.destacados} de ${analise.total} blocos (${(100 * analise.destacados / analise.total).toFixed(1)}%) fora da faixa de ±${k} dispersões, agrupados em ${analise.regioes.length} região(ões).`;
  const colunas = ["#", "Posição (x, y)", "Tamanho", "Erro médio", "Em relação à mediana", "Leitura"];
  const linhas = analise.regioes.slice(0, 12).map((r, i) => {
    const x = r.x0 * analise.lado;
    const y = r.y0 * analise.lado;
    const largura = (r.x1 - r.x0 + 1) * analise.lado;
    const altura = (r.y1 - r.y0 + 1) * analise.lado;
    const razao = analise.mediana > 0 ? (r.media / analise.mediana).toFixed(1) + "×" : "—";
    return [i + 1, `${escala(x)}, ${escala(y)}`, `${escala(largura)} × ${escala(altura)} px (${r.blocos} bloco(s))`,
      r.media.toFixed(1), razao, r.classe > 0 ? "erro bem maior que o resto" : "erro bem menor que o resto"];
  });
  return { resumo, colunas, linhas };
}

function tabelaDeRegioes(analise, fator, k) {
  const caixa = el("div", "regioes-ela");
  const dados = dadosDeRegioes(analise, fator, k);
  caixa.append(el("p", "nota", dados.resumo));
  if (!dados.linhas.length) {
    caixa.append(el("p", "nota", SEM_REGIOES));
    return caixa;
  }
  caixa.append(montarTabela(dados));
  caixa.append(el("p", "nota", LEITURA_REGIOES));
  return caixa;
}

function canvasParaBase64(canvas) {
  return new Promise((ok, falha) => canvas.toBlob((blob) => {
    if (!blob) { falha(new Error("canvas vazio")); return; }
    const leitor = new FileReader();
    leitor.onload = () => ok(String(leitor.result).split(",")[1]);
    leitor.onerror = () => falha(leitor.error);
    leitor.readAsDataURL(blob);
  }, "image/png"));
}

function arquivoParaBase64(arquivo) {
  return new Promise((ok, falha) => {
    const leitor = new FileReader();
    leitor.onload = () => ok(String(leitor.result).split(",")[1]);
    leitor.onerror = () => falha(leitor.error);
    leitor.readAsDataURL(arquivo);
  });
}

// ---------- Visor: original, ELA e planos de bits, com comparação, zoom e lupa ----------

function montarVisorImagem(arquivo, laudo, aoPericiar) {
  const painel = el("section", "painel-grafico");
  painel.append(el("h2", null, "Imagem, análise de nível de erro (ELA) e planos de bits"));
  const semPerdas = ["PNG", "BMP", "GIF", "TIFF"].includes(laudo.formato);
  const abas = el("div", "abas nao-imprimir");
  const visor = el("div", "visor");
  const controles = el("div", "controles nao-imprimir");
  const leitura = el("div", "leitura-visor nao-imprimir");
  const regioes = el("div");
  const nota = el("p", "nota");
  painel.append(abas, visor, controles, leitura, regioes, nota);

  const original = el("img");
  original.alt = "Imagem enviada";
  original.src = URL.createObjectURL(arquivo);
  const tela = el("canvas");            // resultado da análise (ELA ou planos de bits)
  const telaOriginal = el("canvas");    // cópia da imagem decodificada, para comparar
  const sobreposicao = el("canvas");    // destaque dos blocos da ELA
  sobreposicao.className = "sobre";

  const qualidade = controle("Qualidade da recompressão", 50, 99, 90);
  const amplificacao = controle("Amplificação", 1, 60, 20);
  const plano = seletor("Bits mostrados", PLANOS, "baixos:1");
  const { caixa: caixaCanais, canais } = caixasDeCanal();
  const visualizacao = seletor("Visualização", [["lado", "lado a lado com a original"], ["so", "só a análise"], ["mistura", "sobreposta à original"]], "lado");
  const mistura = controle("Opacidade da análise (%)", 0, 100, 60);
  const zoom = controle("Zoom", 1, 8, 1);
  const sensibilidade = controle("Sensibilidade dos blocos", 1, 6, 4);
  const destacar = el("label");
  const caixaDestacar = el("input");
  Object.assign(caixaDestacar, { type: "checkbox", checked: true });
  destacar.append(caixaDestacar, " Destacar blocos com erro fora do padrão");

  let base = null;      // canvas com a imagem decodificada, criado só quando preciso
  let fatorBase = 1;    // < 1 quando a imagem foi reduzida para a análise
  let erro = null;      // erro ELA por pixel (0–255), sem amplificação
  let analise = null;   // estatística por blocos da última ELA
  let modoAtual = "original";

  async function prepararBase() {
    if (base) return base;
    const bitmap = await carregarBitmap(arquivo);
    fatorBase = Math.min(1, MAIOR_LADO / Math.max(bitmap.width, bitmap.height));
    base = telaCom(bitmap, Math.round(bitmap.width * fatorBase), Math.round(bitmap.height * fatorBase));
    telaOriginal.width = base.width;
    telaOriginal.height = base.height;
    telaOriginal.getContext("2d").drawImage(base, 0, 0);
    return base;
  }

  // A visão atual do canvas vira um PNG (sem perdas) para baixar ou abrir numa nova perícia
  const descricaoVisao = () => {
    if (modoAtual === "ela") return `${nomeSemExtensao(arquivo.name)}-ela-q${qualidade.entrada.value}-x${amplificacao.entrada.value}.png`;
    const bits = plano.entrada.value.replace("baixos:", "bits-baixos-").replace("bit:", "bit-");
    const letras = ["R", "G", "B"].filter((_l, k) => canais[k].ligado).join("") || "nenhum";
    return `${nomeSemExtensao(arquivo.name)}-${bits}-${letras}.png`;
  };
  const visaoComoArquivo = () => new Promise((ok) => tela.toBlob((blob) => ok(new File([blob], descricaoVisao(), { type: "image/png" })), "image/png"));
  const baixarVisao = el("button", "botao-secundario", "Baixar esta visão (PNG)");
  baixarVisao.addEventListener("click", async () => {
    const png = await visaoComoArquivo();
    const url = URL.createObjectURL(png);
    const link = el("a");
    link.href = url;
    link.download = png.name;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  });
  const periciarVisao = el("button", "botao-secundario", "Periciar esta visão");
  periciarVisao.addEventListener("click", async () => aoPericiar && aoPericiar(await visaoComoArquivo(), "imagem"));
  const acoesVisao = el("div", "acoes-imagem");

  // --- Leitura do ponto sob o cursor e lupa ---
  const coordenadas = el("span", "coordenadas", "Passe o mouse sobre a imagem para ver a posição e o valor do ponto.");
  const lupaOriginal = el("canvas", "lupa");
  const lupaAnalise = el("canvas", "lupa");
  const LUPA = 150;
  const RAIO = 12; // pixels da base para cada lado do cursor
  for (const l of [lupaOriginal, lupaAnalise]) { l.width = LUPA; l.height = LUPA; }
  const lupas = el("div", "lupas");
  const colunaLupa = (canvas, rotulo) => { const c = el("div", "coluna-lupa"); c.append(canvas, el("span", "nota", rotulo)); return c; };
  lupas.append(colunaLupa(lupaOriginal, "original"), colunaLupa(lupaAnalise, "análise"));
  leitura.append(coordenadas, lupas);

  function desenharLupa(destino, fonte, xb, yb) {
    const ctx = destino.getContext("2d");
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, LUPA, LUPA);
    const lado = 2 * RAIO + 1;
    ctx.drawImage(fonte, xb - RAIO, yb - RAIO, lado, lado, 0, 0, LUPA, LUPA);
    ctx.strokeStyle = "rgba(255,255,255,0.8)";
    ctx.lineWidth = 1;
    const meio = Math.floor(LUPA / 2) + 0.5;
    ctx.beginPath();
    ctx.moveTo(meio, 0); ctx.lineTo(meio, LUPA);
    ctx.moveTo(0, meio); ctx.lineTo(LUPA, meio);
    ctx.stroke();
  }

  function lerPonto(evento, canvas) {
    if (!base) return;
    const r = canvas.getBoundingClientRect();
    const xb = Math.floor((evento.clientX - r.left) * base.width / r.width);
    const yb = Math.floor((evento.clientY - r.top) * base.height / r.height);
    if (xb < 0 || yb < 0 || xb >= base.width || yb >= base.height) return;
    const partes = [`Posição: ${Math.round(xb / fatorBase)}, ${Math.round(yb / fatorBase)} px (na imagem original)`];
    if (modoAtual === "ela" && erro) {
      partes.push(`erro ELA neste ponto: ${erro[yb * base.width + xb]}`);
      if (analise) {
        const bx = Math.floor(xb / analise.lado);
        const by = Math.floor(yb / analise.lado);
        const i = by * analise.nx + bx;
        partes.push(`bloco (${bx + 1}, ${by + 1}): erro médio ${analise.medias[i].toFixed(1)}${analise.classes[i] > 0 ? ", destacado (maior)" : analise.classes[i] < 0 ? ", destacado (menor)" : ""}`);
      }
    } else if (modoAtual === "lsb") {
      const p = base.getContext("2d").getImageData(xb, yb, 1, 1).data;
      partes.push(`valor RGB do pixel: ${p[0]}, ${p[1]}, ${p[2]} (binário ${[p[0], p[1], p[2]].map((v) => v.toString(2).padStart(8, "0")).join(" ")})`);
    }
    coordenadas.textContent = partes.join(" · ");
    desenharLupa(lupaOriginal, telaOriginal, xb, yb);
    desenharLupa(lupaAnalise, tela, xb, yb);
  }

  // --- Quadros com zoom e rolagem sincronizada ---
  function quadro(rotulo, ...canvases) {
    const q = el("div", "quadro");
    q.append(el("span", "rotulo-quadro", rotulo));
    const camada = el("div", "camada");
    camada.append(...canvases);
    q.append(camada);
    return q;
  }

  let rolagem = { x: 0, y: 0 }; // fração rolada, preservada ao trocar o zoom ou a visualização
  function guardarRolagem() {
    const q = visor.querySelector(".quadro");
    if (q && q.scrollWidth > q.clientWidth) rolagem = { x: q.scrollLeft / q.scrollWidth, y: q.scrollTop / q.scrollHeight };
  }

  function montarComparacao() {
    guardarRolagem();
    const fator = +zoom.entrada.value;
    // Zoom 1 = a imagem cabe no quadro (largura disponível e 70% da altura da janela); o tamanho real em
    // pixels só é medido depois de os quadros entrarem na página, no requestAnimationFrame abaixo
    for (const c of [tela, telaOriginal, sobreposicao]) { c.style.width = "100%"; c.style.height = "auto"; }
    const pixelado = fator >= 3;
    const modo = visualizacao.entrada.value;
    const caixa = el("div", "comparacao");
    const quadros = [];
    if (modo === "lado") {
      quadros.push(quadro("Original", telaOriginal), quadro(modoAtual === "ela" ? "ELA" : "Planos de bits", tela, sobreposicao));
    } else if (modo === "mistura") {
      tela.style.opacity = String(+mistura.entrada.value / 100);
      quadros.push(quadro("Original + análise", telaOriginal, tela, sobreposicao));
      tela.classList.add("sobre");
    } else {
      quadros.push(quadro(modoAtual === "ela" ? "ELA" : "Planos de bits", tela, sobreposicao));
    }
    if (modo !== "mistura") { tela.style.opacity = ""; tela.classList.remove("sobre"); }
    quadros.forEach((q) => q.querySelector(".camada").classList.toggle("pixelado", pixelado));
    let sincronizando = false;
    for (const q of quadros) {
      q.addEventListener("scroll", () => {
        if (sincronizando) return;
        sincronizando = true;
        for (const outro of quadros) if (outro !== q) { outro.scrollLeft = q.scrollLeft; outro.scrollTop = q.scrollTop; }
        sincronizando = false;
      });
      const camada = q.querySelector(".camada");
      camada.addEventListener("mousemove", (e) => lerPonto(e, camada.firstElementChild));
    }
    caixa.append(...quadros);
    caixa.classList.toggle("dupla", quadros.length === 2);
    requestAnimationFrame(() => {
      const disponivel = Math.max(120, quadros[0].clientWidth - 2);
      const porAltura = 0.7 * window.innerHeight * base.width / base.height;
      const ajustada = Math.min(base.width, disponivel, porAltura);
      const largura = `${Math.round(ajustada * fator)}px`;
      for (const c of [tela, telaOriginal, sobreposicao]) c.style.width = largura;
      for (const q of quadros) { q.scrollLeft = rolagem.x * q.scrollWidth; q.scrollTop = rolagem.y * q.scrollHeight; }
    });
    return caixa;
  }

  const TEXTOS = {
    original: "A imagem como o navegador a exibe.",
    ela: "Como ler: a imagem é recomprimida em JPEG e a diferença para a original é ampliada. Numa foto que nunca foi editada, áreas parecidas (céu, pele, paredes) ficam com brilho parecido. Um trecho colado ou retocado depois costuma aparecer mais claro ou com textura diferente do entorno. Bordas e áreas de muito detalhe brilham mais naturalmente. A ELA é um indício: imagens regravadas várias vezes, redimensionadas ou vindas de redes sociais dão resultado uniforme mesmo se editadas. Use o zoom (a rolagem dos dois quadros anda junta), a lupa e os blocos destacados para localizar o que examinar."
      + (semPerdas ? " Este arquivo não é JPEG: a ELA foi pensada para JPEG e aqui tende a mostrar só as bordas, sem valor pericial." : ""),
    lsb: "Cada ponto mostra os bits escolhidos de cada canal de cor, esticados para o preto e o branco. Numa imagem comum os bits baixos parecem ruído por toda a área, ou seguem as formas da imagem. Uma faixa com padrão regular ou ruído diferente do resto, em geral começando no topo, sugere dados escondidos por esteganografia LSB; uma figura que não existe na imagem original é uma imagem escondida. Se ela aparecer, experimente \"bits 0 e 1 juntos\" (ou mais bits) até os tons ficarem naturais e use os botões para baixar ou periciar a visão: o PNG gerado é exatamente o que está na tela."
      + (semPerdas ? "" : " Em JPEG esta visão não vale como indício: a compressão com perdas embaralha esses bits."),
  };

  async function mostrar(modo) {
    modoAtual = modo;
    for (const botao of abas.children) botao.classList.toggle("ativa", botao.dataset.modo === modo);
    controles.replaceChildren();
    regioes.replaceChildren();
    acoesVisao.replaceChildren();
    leitura.hidden = modo === "original";
    nota.textContent = TEXTOS[modo];
    if (modo === "original") {
      visor.replaceChildren(original);
      return;
    }
    visor.replaceChildren(el("p", "carregando", "Calculando…"));
    try {
      await prepararBase();
      if (modo === "ela") {
        controles.append(qualidade.caixa, amplificacao.caixa, visualizacao.caixa, zoom.caixa);
        if (visualizacao.entrada.value === "mistura") controles.append(mistura.caixa);
        controles.append(destacar, sensibilidade.caixa);
        acoesVisao.append(baixarVisao);
        controles.append(acoesVisao);
        erro = await calcularEla(base, +qualidade.entrada.value, +amplificacao.entrada.value, tela);
        const k = 7 - +sensibilidade.entrada.value; // sensibilidade maior = limiar mais baixo = mais blocos destacados
        analise = analisarBlocos(erro, base.width, base.height, k);
        sobreposicao.width = base.width;
        sobreposicao.height = base.height;
        if (caixaDestacar.checked) desenharBlocos(sobreposicao, analise, base.width, base.height);
        regioes.append(tabelaDeRegioes(analise, fatorBase, k));
      } else {
        controles.append(plano.caixa, caixaCanais, visualizacao.caixa, zoom.caixa);
        if (visualizacao.entrada.value === "mistura") controles.append(mistura.caixa);
        acoesVisao.append(baixarVisao);
        if (aoPericiar) acoesVisao.append(periciarVisao);
        controles.append(acoesVisao);
        calcularPlano(base, tela, plano.entrada.value, canais);
        sobreposicao.width = base.width;
        sobreposicao.height = base.height;
      }
      visor.replaceChildren(montarComparacao());
      if (fatorBase < 1) nota.textContent += ` A imagem foi reduzida para ${base.width} × ${base.height} px nesta visão; as posições informadas já estão convertidas para a imagem original.`;
    } catch {
      visor.replaceChildren(el("p", "carregando", "O navegador não conseguiu decodificar esta imagem (formato não suportado ou arquivo corrompido)."));
    }
  }

  for (const [modo, rotulo] of [["original", "Original"], ["ela", "Nível de erro (ELA)"], ["lsb", "Planos de bits (LSB)"]]) {
    const botao = el("button", "aba", rotulo);
    botao.dataset.modo = modo;
    botao.addEventListener("click", () => mostrar(modo));
    abas.append(botao);
  }
  const refazer = (qual) => () => { if (modoAtual === qual) mostrar(qual); };
  const refazerAtual = () => { if (modoAtual !== "original") mostrar(modoAtual); };
  qualidade.entrada.addEventListener("change", refazer("ela"));
  amplificacao.entrada.addEventListener("change", refazer("ela"));
  sensibilidade.entrada.addEventListener("change", refazer("ela"));
  caixaDestacar.addEventListener("change", refazer("ela"));
  plano.entrada.addEventListener("change", refazer("lsb"));
  canais.forEach((c) => c.entrada.addEventListener("change", refazer("lsb")));
  visualizacao.entrada.addEventListener("change", refazerAtual);
  // Zoom e opacidade não recalculam nada: só remontam os quadros
  const remontar = () => { if (modoAtual !== "original" && base) visor.replaceChildren(montarComparacao()); };
  zoom.entrada.addEventListener("input", remontar);
  mistura.entrada.addEventListener("input", () => { tela.style.opacity = String(+mistura.entrada.value / 100); });
  original.addEventListener("error", () => {
    visor.replaceChildren(el("p", "carregando", "O navegador não exibe este formato de imagem; os dados do arquivo estão nas seções abaixo."));
  });

  // Seção "Imagem e análises" para o laudo em Word: original, ELA com os controles atuais (e blocos
  // destacados), planos de bits com o plano atual e a tabela de regiões. Tudo calculado aqui, no navegador.
  painel.exportar = async () => {
    const titulo = "Imagem e análises feitas no navegador";
    try {
      await prepararBase();
    } catch {
      return [{ titulo, blocos: [{ tipo: "nota", conteudo: "O navegador não conseguiu decodificar a imagem; as análises visuais não foram geradas." }] }];
    }
    const itens = [];
    const dimensoes = laudo.largura && laudo.altura ? `${laudo.largura} × ${laudo.altura} px` : `${Math.round(base.width / fatorBase)} × ${Math.round(base.height / fatorBase)} px`;
    if (["JPEG", "PNG"].includes(laudo.formato) && arquivo.size <= 12 * 1024 * 1024) {
      itens.push({ nome: "Imagem original, como está no arquivo", mime: laudo.formato === "PNG" ? "image/png" : "image/jpeg",
        base64: await arquivoParaBase64(arquivo), campos: { Dimensões: dimensoes } });
    } else {
      itens.push({ nome: "Imagem original, decodificada pelo navegador", mime: "image/png",
        base64: await canvasParaBase64(telaOriginal), campos: { Dimensões: dimensoes } });
    }
    const q = +qualidade.entrada.value;
    const amp = +amplificacao.entrada.value;
    const telaEla = document.createElement("canvas");
    const erroEla = await calcularEla(base, q, amp, telaEla);
    const k = 7 - +sensibilidade.entrada.value;
    const analiseEla = analisarBlocos(erroEla, base.width, base.height, k);
    if (caixaDestacar.checked) {
      const sobre = document.createElement("canvas");
      desenharBlocos(sobre, analiseEla, base.width, base.height);
      telaEla.getContext("2d").drawImage(sobre, 0, 0);
    }
    itens.push({ nome: `Análise de nível de erro (ELA): recompressão com qualidade ${q}, amplificação ${amp}×${caixaDestacar.checked ? ", blocos fora do padrão destacados (vermelho: erro maior; azul: erro menor)" : ""}`,
      mime: "image/png", base64: await canvasParaBase64(telaEla) });
    const telaBits = document.createElement("canvas");
    calcularPlano(base, telaBits, plano.entrada.value, canais);
    const rotuloPlano = (PLANOS.find(([v]) => v === plano.entrada.value) || [])[1] || plano.entrada.value;
    const letras = ["R", "G", "B"].filter((_l, i) => canais[i].ligado).join(", ") || "nenhum";
    itens.push({ nome: `Planos de bits: ${rotuloPlano}; canais ${letras}`, mime: "image/png", base64: await canvasParaBase64(telaBits) });

    const blocos = [{ tipo: "imagens", itens }];
    const dados = dadosDeRegioes(analiseEla, fatorBase, k);
    blocos.push({ tipo: "tabela", titulo: "Regiões da ELA com erro fora do padrão", colunas: dados.colunas, linhas: dados.linhas,
      total: dados.linhas.length, nota: dados.resumo + (dados.linhas.length ? " " + LEITURA_REGIOES : " " + SEM_REGIOES) });
    if (!dados.linhas.length) blocos.push({ tipo: "nota", conteudo: dados.resumo + " " + SEM_REGIOES });
    blocos.push({ tipo: "nota", conteudo: "Sobre a ELA: " + TEXTOS.ela });
    blocos.push({ tipo: "nota", conteudo: "Sobre os planos de bits: " + TEXTOS.lsb });
    if (fatorBase < 1) blocos.push({ tipo: "nota", conteudo: `A imagem foi reduzida para ${base.width} × ${base.height} px para as análises; as posições da tabela já estão convertidas para a imagem original.` });
    return [{ titulo, blocos }];
  };

  mostrar("original");
  return painel;
}

// ---------- Laudo completo ----------

function montarLaudo(destino, laudo, arquivo, aoPericiar) {
  destino.replaceChildren();
  const cabecalho = el("section", "painel-grafico laudo-cabecalho");
  cabecalho.append(el("h2", null, `Laudo: ${laudo.arquivo.Nome}`));
  cabecalho.append(listaCampos({ ...laudo.arquivo, "Laudo gerado em": new Date().toLocaleString("pt-BR") }));
  cabecalho.append(el("p", "nota", "Os hashes identificam exatamente este arquivo: qualquer alteração, mesmo de um byte, muda os três."));
  destino.append(cabecalho, montarAlertas(laudo.alertas));
  destino.exportarVisor = null; // usado pelo laudo em Word para incluir as imagens do visor
  if (laudo.tipo === "imagem" && arquivo) {
    const visor = montarVisorImagem(arquivo, laudo, aoPericiar);
    destino.append(visor);
    destino.exportarVisor = visor.exportar;
  }
  for (const secao of laudo.secoes) {
    const caixa = el("details", "painel-grafico secao-laudo");
    caixa.open = secao.aberta;
    caixa.append(el("summary", null, secao.titulo));
    if (secao.nota) caixa.append(el("p", "nota", secao.nota));
    secao.blocos.forEach((b) => caixa.append(montarBloco(b, aoPericiar)));
    destino.append(caixa);
  }
}
