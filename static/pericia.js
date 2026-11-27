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
    const acoes = el("div", "acoes-imagem nao-imprimir");
    if (item.base64) {
      const baixar = el("a", "botao-secundario", "Baixar");
      baixar.href = `data:${item.mime};base64,${item.base64}`;
      baixar.download = item.arquivo || item.nome.split("/").pop();
      acoes.append(baixar);
    }
    if (item.periciavel && aoPericiar) {
      const botao = el("button", "botao-secundario", "Periciar esta imagem");
      botao.addEventListener("click", () => aoPericiar(arquivoDeBase64(item)));
      acoes.append(botao);
    }
    if (acoes.children.length) figura.append(acoes);
    grade.append(figura);
  }
  return grade;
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
  for (let i = 0; i < a.length; i += 4) {
    saida.data[i] = Math.min(255, Math.abs(a[i] - b[i]) * amplificacao);
    saida.data[i + 1] = Math.min(255, Math.abs(a[i + 1] - b[i + 1]) * amplificacao);
    saida.data[i + 2] = Math.min(255, Math.abs(a[i + 2] - b[i + 2]) * amplificacao);
    saida.data[i + 3] = 255;
  }
  destino.width = w;
  destino.height = h;
  destino.getContext("2d").putImageData(saida, 0, 0);
}

function calcularLsb(base, destino) {
  const { width: w, height: h } = base;
  const a = base.getContext("2d").getImageData(0, 0, w, h).data;
  const saida = new ImageData(w, h);
  for (let i = 0; i < a.length; i += 4) {
    saida.data[i] = (a[i] & 1) * 255;
    saida.data[i + 1] = (a[i + 1] & 1) * 255;
    saida.data[i + 2] = (a[i + 2] & 1) * 255;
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

function montarVisorImagem(arquivo, laudo) {
  const painel = el("section", "painel-grafico");
  painel.append(el("h2", null, "Imagem e análise de nível de erro (ELA)"));
  const semPerdas = ["PNG", "BMP", "GIF", "TIFF"].includes(laudo.formato);
  const abas = el("div", "abas nao-imprimir");
  const visor = el("div", "visor");
  const controles = el("div", "controles nao-imprimir");
  const nota = el("p", "nota");
  painel.append(abas, visor, controles, nota);

  const original = el("img");
  original.alt = "Imagem enviada";
  original.src = URL.createObjectURL(arquivo);
  const tela = el("canvas");
  const qualidade = controle("Qualidade da recompressão", 50, 99, 90);
  const amplificacao = controle("Amplificação", 1, 60, 20);
  let base = null; // canvas com a imagem decodificada, criado só quando preciso
  let reduzida = false;

  async function prepararBase() {
    if (base) return base;
    const bitmap = await carregarBitmap(arquivo);
    const fator = Math.min(1, MAIOR_LADO / Math.max(bitmap.width, bitmap.height));
    reduzida = fator < 1;
    base = telaCom(bitmap, Math.round(bitmap.width * fator), Math.round(bitmap.height * fator));
    return base;
  }

  const TEXTOS = {
    original: "A imagem como o navegador a exibe.",
    ela: "Como ler: a imagem é recomprimida em JPEG e a diferença para a original é ampliada. Numa foto que nunca foi editada, áreas parecidas (céu, pele, paredes) ficam com brilho parecido. Um trecho colado ou retocado depois costuma aparecer mais claro ou com textura diferente do entorno. Bordas e áreas de muito detalhe brilham mais naturalmente. A ELA é um indício: imagens regravadas várias vezes, redimensionadas ou vindas de redes sociais dão resultado uniforme mesmo se editadas."
      + (semPerdas ? " Este arquivo não é JPEG: a ELA foi pensada para JPEG e aqui tende a mostrar só as bordas, sem valor pericial." : ""),
    lsb: "Cada ponto mostra o bit menos significativo de cada canal de cor. Numa imagem comum o resultado parece ruído por toda a área, ou segue as formas da imagem. Uma faixa com padrão regular ou ruído diferente do resto, em geral começando no topo, sugere dados escondidos por esteganografia LSB."
      + (semPerdas ? "" : " Em JPEG esta visão não vale como indício: a compressão com perdas embaralha esses bits."),
  };

  async function mostrar(modo) {
    for (const botao of abas.children) botao.classList.toggle("ativa", botao.dataset.modo === modo);
    controles.replaceChildren();
    nota.textContent = TEXTOS[modo];
    if (modo === "original") {
      visor.replaceChildren(original);
      return;
    }
    visor.replaceChildren(el("p", "carregando", "Calculando…"));
    try {
      await prepararBase();
      if (modo === "ela") {
        controles.append(qualidade.caixa, amplificacao.caixa);
        await calcularEla(base, +qualidade.entrada.value, +amplificacao.entrada.value, tela);
      } else calcularLsb(base, tela);
      visor.replaceChildren(tela);
      if (reduzida) nota.textContent += ` A imagem foi reduzida para ${base.width} × ${base.height} px nesta visão.`;
    } catch {
      visor.replaceChildren(el("p", "carregando", "O navegador não conseguiu decodificar esta imagem (formato não suportado ou arquivo corrompido)."));
    }
  }

  for (const [modo, rotulo] of [["original", "Original"], ["ela", "Nível de erro (ELA)"], ["lsb", "Bit menos significativo (LSB)"]]) {
    const botao = el("button", "aba", rotulo);
    botao.dataset.modo = modo;
    botao.addEventListener("click", () => mostrar(modo));
    abas.append(botao);
  }
  const refazer = () => { if (abas.querySelector(".ativa")?.dataset.modo === "ela") mostrar("ela"); };
  qualidade.entrada.addEventListener("change", refazer);
  amplificacao.entrada.addEventListener("change", refazer);
  original.addEventListener("error", () => {
    visor.replaceChildren(el("p", "carregando", "O navegador não exibe este formato de imagem; os dados do arquivo estão nas seções abaixo."));
  });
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
  if (laudo.tipo === "imagem" && arquivo) destino.append(montarVisorImagem(arquivo, laudo));
  for (const secao of laudo.secoes) {
    const caixa = el("details", "painel-grafico secao-laudo");
    caixa.open = secao.aberta;
    caixa.append(el("summary", null, secao.titulo));
    if (secao.nota) caixa.append(el("p", "nota", secao.nota));
    secao.blocos.forEach((b) => caixa.append(montarBloco(b, aoPericiar)));
    destino.append(caixa);
  }
}
