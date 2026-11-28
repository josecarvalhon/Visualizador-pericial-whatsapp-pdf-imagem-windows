// Página inicial: cartão do WhatsApp, escolha de arquivo e troca entre início e laudo.
// Depende de pericia.js (el, montarLaudo).

const $ = (id) => document.getElementById(id);
const milhar = new Intl.NumberFormat("pt-BR");
const LIMITE = 100 * 1024 * 1024;

const laudos = []; // {laudo, arquivo}: o botão Voltar do navegador percorre esta lista
let cartaoEscolhido = null;

// ---------- Cartão do WhatsApp ----------

function formularioPasta(estado, aberto) {
  const caixa = el("details");
  caixa.open = aberto;
  caixa.append(el("summary", null, estado.importado ? "Carregar outro backup" : "Carregar um backup"));
  const form = el("form", "form-pasta");
  const rotulo = el("label", "nota", "Caminho da pasta que contém ChatStorage_anon.sqlite e Media\\files, por exemplo C:\\Users\\nome\\Downloads\\resources (pode colar com as aspas do \"Copiar como caminho\"):");
  const campo = el("input");
  Object.assign(campo, { type: "text", value: estado.pasta, spellcheck: false, autocomplete: "off" });
  campo.setAttribute("aria-label", "Caminho da pasta do backup");
  const botao = el("button", "botao-secundario", "Importar");
  botao.type = "submit";
  const aviso = el("p", "nota");
  aviso.setAttribute("role", "status");
  form.append(rotulo, campo, botao, aviso);
  form.addEventListener("submit", async (evento) => {
    evento.preventDefault();
    botao.disabled = true;
    aviso.className = "nota";
    aviso.textContent = "Importando… backups grandes levam alguns minutos.";
    try {
      const resposta = await fetch("/api/whatsapp/importar", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pasta: campo.value }),
      });
      const dados = await resposta.json();
      if (!resposta.ok) throw new Error(dados.erro || "Falha na importação.");
      await carregarEstado(`Backup importado, com ${milhar.format(dados.arquivos_midia)} arquivos de mídia encontrados.`);
    } catch (erro) {
      aviso.className = "nota mensagem-erro";
      aviso.textContent = erro.message;
      botao.disabled = false;
    }
  });
  caixa.append(form);
  if (estado.importado) {
    caixa.append(el("p", "nota", "Importar substitui o backup carregado hoje. Os arquivos do backup são só lidos, nunca alterados."));
  }
  return caixa;
}

async function carregarEstado(mensagem) {
  const destino = $("whatsapp-estado");
  let estado;
  try {
    estado = await (await fetch("/api/whatsapp/estado")).json();
  } catch {
    destino.replaceChildren(el("p", "nota mensagem-erro", "Não foi possível consultar o servidor."));
    return;
  }
  destino.replaceChildren();
  if (mensagem) destino.append(el("p", "nota mensagem-ok", mensagem));
  if (estado.importado) {
    const resumo = el("p", "resumo-backup");
    resumo.append(el("strong", null, milhar.format(estado.conversas)), " conversas e ",
      el("strong", null, milhar.format(estado.mensagens)), ` mensagens, importadas em ${estado.importado_em}.`);
    const abrir = el("a", "botao", "Abrir conversas");
    abrir.href = "/whatsapp";
    destino.append(resumo, abrir);
    if (!estado.pasta_existe) {
      destino.append(el("p", "nota mensagem-erro", `A pasta do backup não está mais em ${estado.pasta}: as conversas abrem, mas fotos e áudios não aparecem.`));
    }
  } else {
    destino.append(el("p", "resumo-backup", "Nenhum backup importado ainda."));
  }
  destino.append(formularioPasta(estado, !estado.importado));
}

// ---------- Perícia ----------

function mostrarInicio() {
  $("inicio").hidden = false;
  $("laudo").hidden = true;
  $("acoes-laudo").hidden = true;
  $("voltar").hidden = true;
  $("titulo").textContent = "Visualizador Pericial: o que você quer examinar?";
  document.title = "Início — Visualizador Pericial";
}

function mostrarLaudo(indice) {
  const { laudo, arquivo } = laudos[indice];
  $("inicio").hidden = true;
  $("laudo").hidden = false;
  $("acoes-laudo").hidden = false;
  $("voltar").hidden = false;
  $("titulo").textContent = "Perícia de arquivo";
  document.title = `Laudo: ${laudo.arquivo.Nome}`;
  montarLaudo($("laudo"), laudo, arquivo, (extraido, cartao) => periciarArquivo(extraido, cartao || undefined));
  window.scrollTo(0, 0);
}

function mostrarAviso(texto, erro) {
  $("inicio").hidden = true;
  $("laudo").hidden = false;
  $("voltar").hidden = false;
  $("acoes-laudo").hidden = true;
  $("laudo").replaceChildren(el("p", erro ? "carregando mensagem-erro" : "carregando", texto));
}

async function periciarArquivo(arquivo, cartao) {
  if (!arquivo) return;
  if (arquivo.size > LIMITE) {
    mostrarAviso(`"${arquivo.name}" tem mais de 100 MB, o limite da perícia.`, true);
    return;
  }
  mostrarAviso(`Analisando ${arquivo.name}…`);
  const envio = new FormData();
  envio.append("arquivo", arquivo);
  if (cartao) envio.append("cartao", cartao);
  try {
    const resposta = await fetch("/api/pericia", { method: "POST", body: envio });
    const laudo = await resposta.json();
    if (!resposta.ok) throw new Error(laudo.erro || "O servidor não conseguiu analisar o arquivo.");
    laudos.push({ laudo, arquivo });
    history.pushState({ laudo: laudos.length - 1 }, "", "#laudo");
    mostrarLaudo(laudos.length - 1);
  } catch (erro) {
    mostrarAviso(erro.message || "Falha ao enviar o arquivo.", true);
  }
}

function escolherArquivo(cartao, aceita) {
  cartaoEscolhido = cartao;
  const seletor = $("seletor");
  seletor.accept = aceita || "";
  seletor.value = "";
  seletor.click();
}

document.querySelectorAll("[data-cartao]").forEach((botao) => {
  botao.addEventListener("click", () => escolherArquivo(botao.dataset.cartao, botao.dataset.aceita));
});
$("seletor").addEventListener("change", (e) => periciarArquivo(e.target.files[0], cartaoEscolhido));
$("outro-arquivo").addEventListener("click", () => escolherArquivo(null, ""));

$("voltar").addEventListener("click", (evento) => {
  evento.preventDefault();
  if (history.state && history.state.laudo !== undefined) history.back();
  else mostrarInicio();
});
window.addEventListener("popstate", (evento) => {
  const indice = evento.state ? evento.state.laudo : undefined;
  if (indice !== undefined && laudos[indice]) mostrarLaudo(indice);
  else mostrarInicio();
});

// Arrastar e soltar em qualquer ponto da página
let arrastos = 0;
window.addEventListener("dragenter", (e) => { e.preventDefault(); arrastos++; document.body.classList.add("arrastando"); });
window.addEventListener("dragleave", () => { if (--arrastos <= 0) { arrastos = 0; document.body.classList.remove("arrastando"); } });
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => {
  e.preventDefault();
  arrastos = 0;
  document.body.classList.remove("arrastando");
  periciarArquivo(e.dataTransfer.files[0], null);
});

// Impressão: abre todas as seções para o laudo sair completo e restaura depois
let fechadas = [];
window.addEventListener("beforeprint", () => {
  fechadas = [...document.querySelectorAll("details.secao-laudo:not([open])")];
  fechadas.forEach((d) => { d.open = true; });
});
window.addEventListener("afterprint", () => fechadas.forEach((d) => { d.open = false; }));
$("imprimir").addEventListener("click", () => window.print());

// Laudo em Word: o servidor monta o .docx a partir do JSON do laudo mais as imagens do visor
$("gerar-docx").addEventListener("click", async () => {
  const atual = history.state && laudos[history.state.laudo];
  if (!atual) return;
  const botao = $("gerar-docx");
  const rotulo = botao.textContent;
  botao.disabled = true;
  botao.textContent = "Gerando…";
  try {
    const extras = $("laudo").exportarVisor ? await $("laudo").exportarVisor() : [];
    const resposta = await fetch("/api/laudo/docx", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ laudo: atual.laudo, extras, gerado_em: new Date().toLocaleString("pt-BR") }),
    });
    if (!resposta.ok) {
      const erro = await resposta.json().catch(() => ({}));
      throw new Error(erro.erro || "O servidor não conseguiu gerar o documento.");
    }
    const blob = await resposta.blob();
    const link = el("a");
    link.href = URL.createObjectURL(blob);
    link.download = `laudo-${atual.laudo.arquivo.Nome.replace(/[^\w.-]+/g, "_")}.docx`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  } catch (erro) {
    alert(erro.message || "Falha ao gerar o documento.");
  } finally {
    botao.disabled = false;
    botao.textContent = rotulo;
  }
});

$("baixar-json").addEventListener("click", () => {
  const atual = history.state && laudos[history.state.laudo];
  if (!atual) return;
  const link = el("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(atual.laudo, null, 2)], { type: "application/json" }));
  link.download = `laudo-${atual.laudo.arquivo.Nome.replace(/[^\w.-]+/g, "_")}.json`;
  link.click();
  URL.revokeObjectURL(link.href);
});

// Recarregar a página com #laudo na barra de endereço volta ao início: o arquivo não é guardado
if (location.hash) history.replaceState(null, "", location.pathname);
carregarEstado();
