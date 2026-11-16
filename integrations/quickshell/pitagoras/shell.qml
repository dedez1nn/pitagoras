// Pitágoras Presença, passo 2: avisos que escalam no desktop.
//
//   75% ou categoria estourada -> toast grande no canto (8 s)
//   90%                        -> toast grande no canto (8 s), texto mais firme
//   100%                       -> overlay que escurece a tela, uma vez por dia
//
//   dia de fechar (restam_dias <= 0) -> tela de fechamento da fatura, uma vez por fatura
//   sempre                            -> HUD no fundo de tela (balança + 3 categorias)
//
// O núcleo não sabe que isto existe: tudo vem de `pitagoras status --json`.
// Cada nível é avisado uma vez por fatura (o overlay, uma vez por dia). O que
// já foi avisado fica em ~/.local/share/gastos/avisos.json.
//
// Rodar:  qs -c pitagoras
// Testar: qs -c pitagoras ipc call pitagoras simular crit   (warn75 | warn90 | crit | fechar)
//         qs -c pitagoras ipc call pitagoras simular fechamento
//         qs -c pitagoras ipc call pitagoras fechamento     (abre o fechamento do mês atual)
//         qs -c pitagoras ipc call pitagoras hud            (liga/desliga o HUD)
//         qs -c pitagoras ipc call pitagoras verificar      (checa agora, como o timer)
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

ShellRoot {
    id: root

    readonly property string home: Quickshell.env("HOME")
    readonly property string bin: Quickshell.env("GASTOS_BIN") || (home + "/.local/bin/pitagoras")
    readonly property string dados: (Quickshell.env("XDG_DATA_HOME") || (home + "/.local/share")) + "/gastos"
    readonly property string painel: home + "/.config/waybar/gastos-painel.sh"
    readonly property string lancar: home + "/.config/waybar/gastos-add.sh"

    // paleta do desktop (a mesma da proposta)
    readonly property color vidro: "#f2101c18"
    readonly property color texto: "#e6f0ec"
    readonly property color mudo: "#8fa59d"
    readonly property color cWarn: "#f0a43a"
    readonly property color cCrit: "#ff6a5c"
    readonly property color cGood: "#4fd1a1"
    function corEstado(e) { return e === "crit" ? cCrit : e === "warn" ? cWarn : cGood }

    property var st: ({})
    property bool hudLigado: true
    readonly property bool hudVisivel: hudLigado && !!st.rotulo && !st.oculto && st.estado !== "vazio"

    // dados da tela de fechamento
    property string fRot: ""
    property string fProx: ""
    property string fEstado: "good"
    property int fTotal: 0
    property int fRec: 0
    property int fPrev: -1
    property string fPrevRot: ""
    property int fN: 0
    property var fCats: []
    property var fechSt: ({})

    readonly property var meses: ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
    function deslocar(rot, d) {
        var p = rot.split("-"), i = meses.indexOf(p[0]), a = parseInt(p[1])
        if (i < 0 || isNaN(a)) return ""
        i += d
        if (i < 0) { i = 11; a-- } else if (i > 11) { i = 0; a++ }
        return meses[i] + "-" + (a < 10 ? "0" + a : a)
    }

    property string modo: ""        // "", "toast" ou "overlay"
    property string tTitulo: ""
    property string tCorpo: ""
    property string tKicker: ""
    property color tCor: cWarn

    function brl(cents) {
        return "R$ " + Math.round(Math.abs(cents) / 100).toLocaleString(Qt.locale("pt_BR"), "f", 0)
    }

    function mostrar(m, kicker, titulo, corpo, cor) {
        tKicker = kicker; tTitulo = titulo; tCorpo = corpo; tCor = cor
        modo = m
        if (m === "toast") toastTimer.restart()
    }

    function dias(st) {
        var d = st.restam_dias
        return d > 1 ? "fecha em " + d + " dias" : d === 1 ? "fecha amanhã" : d === 0 ? "fecha hoje" : "fatura encerrada"
    }

    function maiorDesvio(st) {
        var pior = null
        for (var i = 0; i < st.categorias.length; i++) {
            var c = st.categorias[i]
            var dev = c.gasto_cents - c.orcado_cents
            if (c.orcado_cents > 0 && dev > 0 && (!pior || dev > pior.dev)) pior = { nome: c.nome, dev: dev }
        }
        return pior
    }

    // ---------------------------------------------------- histórico de avisos
    FileView {
        id: avisosFile
        path: root.dados + "/avisos.json"
        blockLoading: true
        printErrors: false
    }

    function lerAvisos() {
        try { return JSON.parse(avisosFile.text()) } catch (e) { return [] }
    }
    function gravarAvisos(l) { avisosFile.setText(JSON.stringify(l)) }

    // ------------------------------------------------------------ decisão
    function processar(saida) {
        var st
        try { st = JSON.parse(saida) } catch (e) { return }
        root.st = st
        if (st.oculto || st.estado === "vazio" || !st.rotulo) return

        var hoje = Qt.formatDate(new Date(), "yyyy-MM-dd")
        var avisos = lerAvisos()
        var chave = function (n) { return st.rotulo + "|" + n + (n === "crit" ? "|" + hoje : "") }
        var ja = function (n) { return avisos.indexOf(chave(n)) >= 0 }

        // dia de fechar: o resumo da fatura toma o lugar dos avisos de orçamento
        if (st.restam_dias <= 0 && !ja("fech")) {
            avisos.push(chave("fech")); gravarAvisos(avisos)
            iniciarFechamento(st)
            return
        }

        var nivel = st.pct >= 100 ? "crit" : st.pct >= 90 ? "n90" : (st.pct >= 75 || st.estouradas.length > 0) ? "n75" : ""
        if (nivel === "" || ja(nivel)) return

        // marca este nível e os anteriores: ao cruzar 90 de uma vez, o de 75 não aparece depois
        var ordem = ["n75", "n90", "crit"]
        for (var i = 0; i <= ordem.indexOf(nivel); i++)
            if (!ja(ordem[i])) avisos.push(chave(ordem[i]))
        gravarAvisos(avisos)

        var restam = st.recebimento_cents - st.total_cents
        var d = dias(st)
        var desvio = maiorDesvio(st)
        if (nivel === "crit") {
            mostrar("overlay", "Pitágoras · orçamento estourado", brl(-restam) + " acima",
                    "A fatura " + d + "." + (desvio ? " O maior desvio é " + desvio.nome + ", com " + brl(desvio.dev) + " acima do previsto." : ""), cCrit)
        } else if (nivel === "n90") {
            mostrar("toast", "Pitágoras · atenção", "Passou de 90% do orçamento",
                    "Restam " + brl(restam) + " e a fatura " + d + "." + (desvio ? " " + desvio.nome + " já estourou." : ""), cWarn)
        } else {
            var so = st.pct < 75 && st.estouradas.length > 0
            mostrar("toast", "Pitágoras · atenção",
                    so ? st.estouradas[0] + " estourou" : "Passou de 75% do orçamento",
                    "Restam " + brl(restam) + " e a fatura " + d + ".", cWarn)
        }
    }

    // ------------------------------------------------------- fechamento
    function iniciarFechamento(st) {
        fechSt = st
        fPrevRotAlvo = deslocar(st.rotulo, -1)
        if (fPrevRotAlvo === "") { montarFechamento(null); return }
        prev.command = [bin, "resumo", "--mes", fPrevRotAlvo, "--json"]
        prev.running = true
    }
    property string fPrevRotAlvo: ""

    function montarFechamento(d) {
        var st = fechSt
        fRot = st.rotulo
        fProx = deslocar(st.rotulo, 1)
        fEstado = st.estado
        fTotal = st.total_cents
        fRec = st.recebimento_cents
        fN = st.n
        fPrev = d && d.totais ? d.totais.total_cents : -1
        fPrevRot = fPrevRotAlvo
        var c = st.categorias.slice().filter(function (x) { return x.gasto_cents > 0 })
        c.sort(function (a, b) { return b.gasto_cents - a.gasto_cents })
        fCats = c.slice(0, 5)
        modo = "fechamento"
    }

    function abrirProximo() {
        Quickshell.execDetached([bin, "mes", "novo", fProx])
        modo = ""
        verificarEm.restart()
    }
    Timer { id: verificarEm; interval: 1500; onTriggered: root.verificar() }

    Process {
        id: prev
        stdout: StdioCollector {
            onStreamFinished: {
                var d = null
                try { d = JSON.parse(text) } catch (e) {}
                root.montarFechamento(d)
            }
        }
    }

    Process {
        id: consulta
        command: [root.bin, "status", "--json"]
        stdout: StdioCollector { onStreamFinished: root.processar(text) }
    }
    function verificar() { if (!consulta.running) consulta.running = true }

    Timer { interval: 60000; running: true; repeat: true; triggeredOnStart: true; onTriggered: root.verificar() }
    Timer { id: toastTimer; interval: 8000; onTriggered: if (root.modo === "toast") root.modo = "" }

    // "Adiar 1h": esquece o aviso crítico de hoje e checa de novo daqui a uma hora.
    Timer { id: adiarTimer; interval: 3600000; onTriggered: root.verificar() }
    function adiar() {
        var avisos = lerAvisos().filter(function (c) { return c.indexOf("|crit|") < 0 })
        gravarAvisos(avisos)
        modo = ""
        adiarTimer.restart()
    }
    function abrir(cmd) { Quickshell.execDetached([cmd]); modo = "" }

    IpcHandler {
        target: "pitagoras"
        function verificar(): void { root.verificar() }
        function hud(): void { root.hudLigado = !root.hudLigado }
        function fechamento(): void { if (root.st.rotulo) root.iniciarFechamento(root.st) }
        function simular(nivel: string): void {
            if (nivel === "warn75") root.mostrar("toast", "Pitágoras · atenção", "Passou de 75% do orçamento", "Restam R$ 512 e a fatura fecha em 3 dias.", root.cWarn)
            else if (nivel === "warn90") root.mostrar("toast", "Pitágoras · atenção", "Passou de 90% do orçamento", "Restam R$ 190 e a fatura fecha em 3 dias. Lazer já estourou.", root.cWarn)
            else if (nivel === "crit") root.mostrar("overlay", "Pitágoras · orçamento estourado", "R$ 256 acima", "A fatura fecha em 3 dias. O maior desvio é Lazer, com R$ 310 acima do previsto.", root.cCrit)
            else if (nivel === "fechamento") {
                root.fRot = "Nov-26"; root.fProx = "Dez-26"; root.fEstado = "warn"
                root.fTotal = 336000; root.fRec = 320000; root.fN = 41; root.fPrev = 298000; root.fPrevRot = "Out-26"
                root.fCats = [
                    { nome: "Mercado", gasto_cents: 142000, orcado_cents: 160000, estado: "good" },
                    { nome: "Lazer", gasto_cents: 90000, orcado_cents: 50000, estado: "crit" },
                    { nome: "Transporte", gasto_cents: 64000, orcado_cents: 70000, estado: "warn" },
                    { nome: "Assinaturas", gasto_cents: 40000, orcado_cents: 40000, estado: "warn" }
                ]
                root.modo = "fechamento"
            }
            else root.modo = ""
        }
    }

    // ------------------------------------------------------------- toast
    PanelWindow {
        id: toast
        visible: root.modo === "toast"
        anchors { top: true; right: true }
        margins { top: 64; right: 12 }
        implicitWidth: 340
        implicitHeight: tbox.implicitHeight
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "pitagoras-toast"

        Rectangle {
            id: tbox
            width: parent.width
            implicitHeight: col.implicitHeight + 28
            radius: 14
            color: root.vidro
            border.width: 1
            border.color: Qt.alpha(root.tCor, 0.6)

            ColumnLayout {
                id: col
                anchors { left: parent.left; right: parent.right; top: parent.top; margins: 16; topMargin: 14 }
                spacing: 4
                Text { text: root.tKicker.toUpperCase(); color: root.mudo; font.pixelSize: 10; font.letterSpacing: 1.4; font.family: "JetBrains Mono" }
                Text { text: root.tTitulo; color: root.tCor; font.pixelSize: 17; font.bold: true; font.family: "Space Grotesk"; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                Text { text: root.tCorpo; color: root.texto; font.pixelSize: 13; Layout.fillWidth: true; wrapMode: Text.WordWrap }
            }
            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.abrir(root.painel) }
        }
    }

    // ----------------------------------------------------------- overlay
    PanelWindow {
        id: overlay
        visible: root.modo === "overlay"
        anchors { top: true; bottom: true; left: true; right: true }
        color: "#a6050807"
        exclusionMode: ExclusionMode.Ignore
        focusable: true
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "pitagoras-overlay"

        Item {
            anchors.fill: parent
            focus: true
            Keys.onEscapePressed: root.modo = ""
            MouseArea { anchors.fill: parent; onClicked: root.modo = "" }

            Rectangle {
                anchors.centerIn: parent
                width: Math.min(460, parent.width - 48)
                height: ocol.implicitHeight + 48
                radius: 18
                color: root.vidro
                border.width: 2
                border.color: root.cCrit

                MouseArea { anchors.fill: parent }   // clicar no cartão não fecha

                ColumnLayout {
                    id: ocol
                    anchors { left: parent.left; right: parent.right; top: parent.top; margins: 24 }
                    spacing: 8
                    Text { text: root.tKicker.toUpperCase(); color: root.cCrit; font.pixelSize: 11; font.letterSpacing: 1.6; font.family: "JetBrains Mono" }
                    Text { text: root.tTitulo; color: root.texto; font.pixelSize: 44; font.bold: true; font.family: "Space Grotesk" }
                    Text { text: root.tCorpo; color: root.mudo; font.pixelSize: 14; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                    RowLayout {
                        Layout.topMargin: 12
                        spacing: 8
                        Repeater {
                            model: [
                                { t: "Ver painel", p: true, a: 0 },
                                { t: "Lançar gasto", p: false, a: 1 },
                                { t: "Adiar 1h", p: false, a: 2 }
                            ]
                            delegate: Rectangle {
                                required property var modelData
                                implicitWidth: lbl.implicitWidth + 28
                                implicitHeight: 34
                                radius: 8
                                color: modelData.p ? root.cCrit : "#24ffffff"
                                Text { id: lbl; anchors.centerIn: parent; text: modelData.t; font.pixelSize: 13; font.bold: modelData.p
                                       font.family: "JetBrains Mono"; color: modelData.p ? "#1a0705" : root.texto }
                                MouseArea {
                                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                    onClicked: modelData.a === 0 ? root.abrir(root.painel) : modelData.a === 1 ? root.abrir(root.lancar) : root.adiar()
                                }
                            }
                        }
                    }
                    Text { text: "Esc fecha"; color: root.mudo; font.pixelSize: 11; font.family: "JetBrains Mono" }
                }
            }
        }
    }
    // --------------------------------------------------------------- HUD
    // Camada de fundo: aparece quando a área de trabalho está livre e some
    // atrás de qualquer janela. Não pega clique nem foco.
    PanelWindow {
        id: hud
        visible: root.hudVisivel
        anchors { top: true; left: true }
        margins { top: 80; left: 40 }
        implicitWidth: 340
        implicitHeight: hcol.implicitHeight
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Background
        WlrLayershell.namespace: "pitagoras-hud"

        readonly property color cor: root.corEstado(root.st.estado)
        readonly property var top3: {
            var c = (root.st.categorias || []).filter(function (x) { return x.orcado_cents > 0 })
            c.sort(function (a, b) { return b.pct_do_orcamento - a.pct_do_orcamento })
            return c.slice(0, 3)
        }

        ColumnLayout {
            id: hcol
            width: parent.width
            spacing: 14
            Text {
                text: ("Fatura " + (root.st.rotulo || "") + " · " + root.dias(root.st)).toUpperCase()
                color: root.mudo; font.pixelSize: 10; font.letterSpacing: 1.4; font.family: "JetBrains Mono"
            }
            // Balança: o prato da esquerda leva os gastos, o da direita o que entra
            // (recebimento). Pesa mais à esquerda quando o gasto passa de 100%.
            Canvas {
                id: balanca
                // só aparece desequilibrada (mesma regra e mesmo ângulo da Waybar)
                visible: Math.abs(alvo) >= 0.5
                Layout.preferredWidth: 330; Layout.preferredHeight: visible ? 240 : 0
                property real alvo: Math.max(-25, Math.min(25, ((root.st.pct || 0) - 100) * 0.30))
                property real ang: alvo
                property color cor: hud.cor
                Behavior on ang { NumberAnimation { duration: 700; easing.type: Easing.OutBack } }
                onAngChanged: requestPaint()
                onCorChanged: requestPaint()
                onPaint: {
                    var c = getContext("2d"); c.reset()
                    c.scale(width / 240, width / 240)
                    var cx = 120, topo = 34, L = 92, a = ang * Math.PI / 180
                    var fio = "#8cffffff"
                    c.lineCap = "round"; c.lineJoin = "round"
                    // base e coluna
                    c.strokeStyle = fio; c.lineWidth = 4
                    c.beginPath(); c.moveTo(cx - 34, 150); c.lineTo(cx + 34, 150); c.stroke()
                    c.beginPath(); c.moveTo(cx, 150); c.lineTo(cx, topo); c.stroke()
                    // travessa
                    var lx = cx - L * Math.cos(a), ly = topo + L * Math.sin(a)
                    var rx = cx + L * Math.cos(a), ry = topo - L * Math.sin(a)
                    c.lineWidth = 5
                    c.beginPath(); c.moveTo(lx, ly); c.lineTo(rx, ry); c.stroke()
                    // pratos: dois fios e uma concha
                    var pct = root.st.pct || 0
                    var passou = pct >= 100
                    var bloco = passou ? "#ff4d4d" : "#3ddc84"
                    var hg = 14 + 22 * Math.min(pct, 200) / 200   // bloco dos gastos cresce com o gasto
                    var prato = function (x, y, col, rotulo, h) {
                        c.strokeStyle = fio; c.lineWidth = 1.5
                        c.beginPath(); c.moveTo(x, y); c.lineTo(x - 30, y + 50); c.moveTo(x, y); c.lineTo(x + 30, y + 50); c.stroke()
                        c.fillStyle = col
                        c.beginPath(); c.moveTo(x - 34, y + 50); c.arc(x, y + 50, 34, 0, Math.PI, false); c.closePath(); c.fill()
                        c.fillStyle = bloco; c.strokeStyle = "#66000000"; c.lineWidth = 1
                        c.fillRect(x - 17, y + 50 - h, 34, h); c.strokeRect(x - 17, y + 50 - h, 34, h)
                        c.fillStyle = "#b3e6f0ec"; c.font = "10px JetBrains Mono"; c.textAlign = "center"
                        c.fillText(rotulo, x, y + 78)
                    }
                    prato(lx, ly, cor, "gastos", hg)
                    prato(rx, ry, "#6fe6f0ec", "entra", 24)
                    // pino
                    c.fillStyle = "#e6f0ec"
                    c.beginPath(); c.arc(cx, topo, 6, 0, Math.PI * 2); c.fill()
                }
            }
            RowLayout {
                spacing: 10
                Text { text: Math.round(root.st.pct || 0) + "%"; color: root.texto; font.pixelSize: 30; font.bold: true; font.family: "Space Grotesk" }
                Text { text: root.brl(root.st.total_cents || 0) + " de " + root.brl(root.st.recebimento_cents || 0)
                       color: root.mudo; font.pixelSize: 11; font.family: "JetBrains Mono" }
            }
            Repeater {
                model: hud.top3
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true; spacing: 8
                    Text { text: modelData.nome; color: root.mudo; font.pixelSize: 11; font.family: "JetBrains Mono"
                           Layout.preferredWidth: 84; elide: Text.ElideRight }
                    Rectangle {
                        Layout.fillWidth: true; height: 5; radius: 3; color: "#1affffff"
                        Rectangle { width: parent.width * Math.min(modelData.pct_do_orcamento / 100, 1); height: parent.height; radius: 3
                                    color: root.corEstado(modelData.estado) }
                    }
                    Text { text: Math.round(modelData.pct_do_orcamento) + "%"; color: root.mudo; font.pixelSize: 11
                           font.family: "JetBrains Mono"; Layout.preferredWidth: 34; horizontalAlignment: Text.AlignRight }
                }
            }
        }
    }

    // -------------------------------------------------------- fechamento
    PanelWindow {
        id: fechamento
        visible: root.modo === "fechamento"
        anchors { top: true; bottom: true; left: true; right: true }
        color: "#bf050807"
        exclusionMode: ExclusionMode.Ignore
        focusable: true
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "pitagoras-fechamento"

        readonly property color cor: root.corEstado(root.fEstado)

        Item {
            anchors.fill: parent
            focus: true
            Keys.onEscapePressed: root.modo = ""
            MouseArea { anchors.fill: parent; onClicked: root.modo = "" }

            Rectangle {
                anchors.centerIn: parent
                width: Math.min(560, parent.width - 48)
                height: fcol.implicitHeight + 56
                radius: 18
                color: root.vidro
                border.width: 2
                border.color: fechamento.cor
                MouseArea { anchors.fill: parent }

                ColumnLayout {
                    id: fcol
                    anchors { left: parent.left; right: parent.right; top: parent.top; margins: 28 }
                    spacing: 8
                    Text { text: "Pitágoras · fechamento da fatura " + root.fRot; color: fechamento.cor; font.pixelSize: 11
                           font.letterSpacing: 1.4; font.family: "JetBrains Mono"; textFormat: Text.PlainText }
                    Text { text: root.brl(root.fTotal); color: root.texto; font.pixelSize: 52; font.bold: true; font.family: "Space Grotesk" }
                    Text {
                        text: "de " + root.brl(root.fRec) + " (" + Math.round(root.fRec > 0 ? root.fTotal * 100 / root.fRec : 0) + "%) em " + root.fN + " lançamentos"
                        color: root.mudo; font.pixelSize: 14
                    }
                    Text {
                        visible: root.fPrev > 0
                        readonly property real d: root.fPrev > 0 ? (root.fTotal - root.fPrev) * 100 / root.fPrev : 0
                        text: (d >= 0 ? "▲ " : "▼ ") + Math.abs(Math.round(d)) + "% em relação a " + root.fPrevRot + " (" + root.brl(root.fPrev) + ")"
                        color: d > 0 ? root.cWarn : root.cGood; font.pixelSize: 13; font.family: "JetBrains Mono"
                    }
                    Item { Layout.preferredHeight: 6 }
                    Repeater {
                        model: root.fCats
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true; spacing: 10
                            Text { text: modelData.nome; color: root.texto; font.pixelSize: 13; Layout.preferredWidth: 110; elide: Text.ElideRight }
                            Rectangle {
                                Layout.fillWidth: true; height: 6; radius: 3; color: "#1affffff"
                                Rectangle {
                                    width: parent.width * (modelData.orcado_cents > 0 ? Math.min(modelData.gasto_cents / modelData.orcado_cents, 1) : 1)
                                    height: parent.height; radius: 3; color: root.corEstado(modelData.estado)
                                }
                            }
                            Text { text: root.brl(modelData.gasto_cents) + (modelData.orcado_cents > 0 ? " / " + root.brl(modelData.orcado_cents) : "")
                                   color: root.mudo; font.pixelSize: 11; font.family: "JetBrains Mono"
                                   Layout.preferredWidth: 130; horizontalAlignment: Text.AlignRight }
                        }
                    }
                    RowLayout {
                        Layout.topMargin: 14
                        spacing: 8
                        Repeater {
                            model: [
                                { t: "Abrir " + root.fProx, p: true, a: 0 },
                                { t: "Ver painel", p: false, a: 1 },
                                { t: "Depois", p: false, a: 2 }
                            ]
                            delegate: Rectangle {
                                required property var modelData
                                implicitWidth: flbl.implicitWidth + 28
                                implicitHeight: 34
                                radius: 8
                                color: modelData.p ? fechamento.cor : "#24ffffff"
                                Text { id: flbl; anchors.centerIn: parent; text: modelData.t; font.pixelSize: 13; font.bold: modelData.p
                                       font.family: "JetBrains Mono"; color: modelData.p ? "#06100c" : root.texto }
                                MouseArea {
                                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                    onClicked: modelData.a === 0 ? root.abrirProximo() : modelData.a === 1 ? root.abrir(root.painel) : root.modo = ""
                                }
                            }
                        }
                    }
                    Text { text: "Abrir o próximo mês lança as assinaturas e parcelas dele. Esc fecha."; color: root.mudo; font.pixelSize: 11 }
                }
            }
        }
    }
}
