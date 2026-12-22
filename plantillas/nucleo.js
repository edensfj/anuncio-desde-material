/* Núcleo común de las plantillas de motion graphics (motion.py lo inserta en cada HTML).
   Reglas: todo depende solo de t (segundos desde el inicio del elemento). Sin relojes, sin CSS animado, sin azar. */
(function () {
  'use strict';
  var F = window.PZ_FORMATO || {ancho: 1080, alto: 1920, zona: {arriba: 0.1, abajo: 0.1, lados: 0.06}};
  var M = window.PZ_MARCA || {};
  var DAT = window.PZ_DATOS || {duracion: 4, datos: {}};
  var PZ = (window.PZ = {});

  window.__avisos = window.__avisos || [];
  PZ.avisos = window.__avisos;
  PZ.aviso = function (m) { if (PZ.avisos.indexOf(m) < 0) PZ.avisos.push(m); };
  PZ.datos = DAT.datos || {};
  PZ.D = DAT.duracion || 4;
  PZ.W = F.ancho;
  PZ.H = F.alto;
  PZ.u = Math.min(F.ancho, F.alto) / 1080;           // unidad: 1 u = 1 px en un formato de 1080 de lado corto
  var z = F.zona || {};
  var zA = z.arriba != null ? z.arriba : 0.08, zB = z.abajo != null ? z.abajo : 0.08, zL = z.lados != null ? z.lados : 0.06;
  PZ.caja = {x: zL * F.ancho, y: zA * F.alto, w: (1 - 2 * zL) * F.ancho, h: (1 - zA - zB) * F.alto};

  var P0 = {primario: '#2b5b84', secundario: '#1d3f5e', acento: '#ffd343', fondo: '#ffffff', texto: '#1a1a1a'};
  var P = PZ.P = Object.assign({}, M.paleta || {});
  Object.keys(P0).forEach(function (k) { if (!P[k]) P[k] = P0[k]; });

  // --- Contraste (WCAG) -------------------------------------------------------------------------------------------
  function canal(c) { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); }
  PZ.lum = function (hex) {
    var n = parseInt(String(hex).replace('#', ''), 16);
    return 0.2126 * canal((n >> 16) & 255) + 0.7152 * canal((n >> 8) & 255) + 0.0722 * canal(n & 255);
  };
  PZ.contraste = function (a, b) {
    var x = PZ.lum(a), y = PZ.lum(b);
    if (x < y) { var t = x; x = y; y = t; }
    return (x + 0.05) / (y + 0.05);
  };
  PZ.contrasteLum = function (l1, l2) {
    var a = Math.max(l1, l2), b = Math.min(l1, l2);
    return (a + 0.05) / (b + 0.05);
  };
  // Placa del logo: si su luminancia media (M.logo_lum, de motion.py) no llega a 2:1 sobre el fondo, se pone sobre una
  // placa blanca o del color oscuro de la paleta, la que más contraste dé con el logo. Devuelve el color o null.
  PZ.placaLogo = function (fondo) {
    var L = M.logo_lum;
    if (typeof L !== 'number') return null;
    if (PZ.contrasteLum(L, PZ.lum(fondo)) >= 2) return null;
    var mejor = null, mejorC = -1;
    ['#ffffff', P.secundario, P.texto].forEach(function (c) {
      var v = PZ.contrasteLum(PZ.lum(c), L);
      if (v > mejorC) { mejorC = v; mejor = c; }
    });
    return mejor;
  };
  // Mezcla lineal de dos colores hex de 6 cifras (k = 0 → a, k = 1 → b)
  PZ.mezcla = function (a, b, k) {
    var A = parseInt(a.slice(1), 16), B = parseInt(b.slice(1), 16), out = '#';
    [16, 8, 0].forEach(function (sh) {
      var x = (A >> sh) & 255, y = (B >> sh) & 255;
      out += Math.round(x + (y - x) * k).toString(16).padStart(2, '0');
    });
    return out;
  };
  // Primer color legible (≥ 4,5:1) sobre el fondo: el preferido, luego el texto de marca, blanco y negro.
  PZ.texto = function (fondo, pref) {
    var cands = [pref, P.texto, '#ffffff', '#000000'];
    for (var i = 0; i < cands.length; i++) if (cands[i] && PZ.contraste(cands[i], fondo) >= 4.5) return cands[i];
    return null;
  };
  // Devuelve {fondo, texto}. Si el texto no llega a 4,5:1, cambia el fondo por otro color de la paleta (o blanco/negro) y avisa.
  PZ.par = function (fondo, pref) {
    var t = PZ.texto(fondo, pref);
    if (t) return {fondo: fondo, texto: t};
    var otros = [P.primario, P.secundario, P.acento, P.fondo, '#ffffff', '#000000'];
    for (var i = 0; i < otros.length; i++) {
      t = PZ.texto(otros[i], pref);
      if (t) { PZ.aviso('Contraste bajo sobre ' + fondo + ': uso el fondo ' + otros[i] + ' para que el texto se lea.'); return {fondo: otros[i], texto: t}; }
    }
    PZ.aviso('Sin contraste de 4,5:1 sobre ' + fondo + ' con los colores de la marca.');
    return {fondo: fondo, texto: PZ.contraste('#ffffff', fondo) >= PZ.contraste('#000000', fondo) ? '#ffffff' : '#000000'};
  };

  // --- Tiempo: funciones de easing y progreso (solo de t) ----------------------------------------------------------
  PZ.clamp = function (x, a, b) { a = a == null ? 0 : a; b = b == null ? 1 : b; return Math.min(b, Math.max(a, x)); };
  PZ.expo = function (x) { x = PZ.clamp(x); return x >= 1 ? 1 : 1 - Math.pow(2, -10 * x); };
  PZ.cubic = function (x) { x = PZ.clamp(x); return 1 - Math.pow(1 - x, 3); };
  PZ.inout = function (x) { x = PZ.clamp(x); return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; };
  // 0 → 1 entre t0 y t0+dur, con el easing dado (expo-out por defecto)
  PZ.prog = function (t, t0, dur, f) { return (f || PZ.expo)(dur > 0 ? (t - t0) / dur : (t >= t0 ? 1 : 0)); };
  // 1 durante el elemento y baja a 0 en sus últimos d segundos (salida rápida)
  PZ.salida = function (t, D, d) { d = d || 0.25; return PZ.clamp((D - t) / d); };
  PZ.pulso = function (t, periodo, amp) { return 1 + amp * Math.sin(2 * Math.PI * t / periodo); };

  // --- Formas geométricas de la paleta, en movimiento lento -------------------------------------------------------
  PZ.formas = function (capa, colores) {
    var m = Math.min(PZ.W, PZ.H);
    PZ._formas = [
      {tipo: 'c', x: 0.86, y: 0.10, r: 0.30, c: colores[0], o: 0.14, a: 0.035, p: 9, f: 0, g: 0},
      {tipo: 'c', x: 0.02, y: 0.80, r: 0.42, c: colores[1], o: 0.10, a: 0.030, p: 11, f: 2.1, g: 0},
      {tipo: 'r', x: 0.74, y: 0.74, r: 0.20, c: colores[0], o: 0.10, a: 0.025, p: 13, f: 4.2, g: 30}
    ].map(function (s) {
      var d = document.createElement('div');
      d.className = 'forma';
      var lado = s.r * m;
      d.style.width = lado + 'px';
      d.style.height = lado + 'px';
      d.style.left = (s.x * PZ.W) + 'px';
      d.style.top = (s.y * PZ.H) + 'px';
      d.style.background = s.c;
      d.style.opacity = s.o;
      d.style.borderRadius = s.tipo === 'c' ? '50%' : (lado * 0.18) + 'px';
      capa.appendChild(d);
      s.el = d;
      return s;
    });
  };
  PZ.moverFormas = function (t) {
    if (!PZ._formas) return;
    var m = Math.min(PZ.W, PZ.H);
    PZ._formas.forEach(function (s) {
      var dx = Math.sin(2 * Math.PI * t / s.p + s.f) * s.a * m;
      var dy = Math.cos(2 * Math.PI * t / s.p + s.f) * s.a * m * 0.6;
      s.el.style.transform = 'translate(' + dx.toFixed(2) + 'px,' + dy.toFixed(2) + 'px) rotate(' + (s.g + t * 3).toFixed(3) + 'deg)';
    });
  };

  // --- Texto: ajuste de cuerpo (medido en el navegador, nunca se desborda) ----------------------------------------
  // Busca el mayor tamaño (px) entre min y max para que cada elemento quepa en «ancho» y, si se da, el contenedor en «alto».
  // envuelve: el texto puede partirse en varias líneas dentro de «ancho» (así el tamaño sube sin desbordar).
  // aplicar(s): opcional; fija también otros elementos (p. ej. iconos) al tamaño s que se prueba.
  PZ.ajustar = function (els, o) {
    var lo = o.min || 10, hi = o.max, cont = o.contenedor || null;
    // border-box: el relleno del resalte cuenta dentro de «ancho»
    // text-wrap: balance reparte las líneas partidas (sin una palabra sola al final)
    if (o.envuelve) els.forEach(function (e) {
      e.style.whiteSpace = 'normal'; e.style.boxSizing = 'border-box'; e.style.maxWidth = o.ancho + 'px'; e.style.textWrap = 'balance';
    });
    function cabe(s) {
      els.forEach(function (e) { e.style.fontSize = s + 'px'; });
      if (o.aplicar) o.aplicar(s);
      for (var j = 0; j < els.length; j++) if (Math.max(els[j].offsetWidth, els[j].scrollWidth) > o.ancho + 0.5) return false;
      if (cont && o.alto && cont.offsetHeight > o.alto + 0.5) return false;
      return true;
    }
    if (cabe(hi)) return hi;
    for (var i = 0; i < 22; i++) { var mid = (lo + hi) / 2; if (cabe(mid)) lo = mid; else hi = mid; }
    cabe(lo);
    if (!cabe(lo)) PZ.aviso('Un texto no cabe ni al tamaño mínimo: «' + (els[0] && els[0].textContent) + '».');
    return lo;
  };
  // Centra verticalmente un contenedor de altura automática dentro de la zona segura.
  PZ.centrar = function (cont) {
    cont.style.top = (PZ.caja.y + (PZ.caja.h - cont.offsetHeight) / 2).toFixed(2) + 'px';
  };

  // --- Construcción del DOM (siempre con textContent: nada de HTML a partir de datos) -----------------------------
  PZ.el = function (tag, cls, padre, estilo) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (estilo) Object.keys(estilo).forEach(function (k) { e.style[k] = estilo[k]; });
    if (padre) padre.appendChild(e);
    return e;
  };
  // Línea de texto: <div class="linea"><span class="txt [tit] [resalte]">…</span></div>
  PZ.linea = function (texto, cls, padre) {
    var d = PZ.el('div', 'linea', padre);
    var s = PZ.el('span', 'txt ' + (cls || ''), d);
    s.textContent = texto;
    return {linea: d, span: s};
  };
  PZ.svg = function (html, cls) {
    var d = document.createElement('span');
    d.className = 'icono ' + (cls || '');
    d.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" width="1em" height="1em">' + html + '</svg>';
    return d;
  };
  // Web sin http(s)://, sin www. y sin barra final
  PZ.limpiarUrl = function (u) { return String(u || '').replace(/^https?:\/\//, '').replace(/^www\./, '').replace(/\/+$/, ''); };
  // Tiempo de entrada del elemento i de n (segundos desde su inicio): el de datos.tiempos[i] si existe; si no, uniforme
  // en el primer «frac» del elemento.
  PZ.entradaT = function (i, n, frac) {
    var T = PZ.datos.tiempos;
    if (T && typeof T[i] === 'number') return T[i];
    return (i + 0.5) * (frac || 0.6) * PZ.D / Math.max(n, 1);
  };
  // Deriva suave de la caja de texto: elipse de ±6 u (horizontal) y ±3 u (vertical) con periodo de 5 s. Solo depende de t.
  // No se detiene nunca (un vaivén sinusoidal se para en sus extremos y deja tramos congelados en el vídeo).
  PZ.vaiven = function (el, t) {
    var w = 2 * Math.PI * t / 5;
    el.style.transform = 'translate(' + (6 * PZ.u * Math.sin(w)).toFixed(2) + 'px,' + (3 * PZ.u * Math.cos(w)).toFixed(2) + 'px)';
  };
  // Empuje de cámara lento: escala de 1,00 a 1,04 a lo largo del elemento (solo depende de t). Lo llaman las plantillas
  // de base; la capa superior no lo usa (sus cartelas tienen que quedarse quietas).
  PZ.camara = function (t) {
    var p = document.getElementById('pieza');
    p.style.transformOrigin = '50% 50%';
    p.style.transform = 'scale(' + (1 + 0.04 * PZ.clamp(t / PZ.D)).toFixed(5) + ')';
  };

  // --- Cartela de tercio inferior: título y subtítulo; entra por la izquierda y sale al final ----------------------
  // padre: contenedor absoluto de la pieza. o.y: posición vertical (fracción de la zona segura). Devuelve {el, cuadro(tl, D)}.
  PZ.cartela = function (padre, datos, o) {
    o = o || {};
    var col = PZ.par(P.primario, P.texto);
    var anchoCaja = PZ.caja.w * (o.ancho || 0.8);
    var box = PZ.el('div', 'cartela', padre, {left: PZ.caja.x + 'px', top: '0px', width: anchoCaja + 'px',
      background: col.fondo, color: col.texto});
    var franja = (12 * PZ.u);
    PZ.el('div', '', box, {position: 'absolute', left: '0px', top: '0px', bottom: '0px', width: franja + 'px', background: P.acento});
    var pad = 30 * PZ.u;
    var cont = PZ.el('div', 'cartela-cont', box, {padding: pad + 'px', paddingLeft: (pad + franja) + 'px', boxSizing: 'border-box'});
    var tit = PZ.linea(datos.titulo || '', 'tit', cont);
    var sub = datos.subtitulo ? PZ.linea(datos.subtitulo, '', cont) : null;
    var disponible = anchoCaja - 2 * pad - franja;
    PZ.ajustar([tit.span], {ancho: disponible, max: 96 * PZ.u, min: 16 * PZ.u});
    if (sub) PZ.ajustar([sub.span], {ancho: disponible, max: 46 * PZ.u, min: 14 * PZ.u});
    var alto = box.offsetHeight;
    box.style.top = (PZ.caja.y + PZ.caja.h * (o.y == null ? 0.58 : o.y) - alto / 2).toFixed(2) + 'px';
    return {
      el: box,
      cuadro: function (tl, D) {
        var p = PZ.prog(tl, 0, 0.5);
        var out = PZ.salida(tl, D, 0.25);
        box.style.opacity = (PZ.clamp(p * 1.5) * out).toFixed(4);
        box.style.transform = 'translateX(' + ((1 - p) * -70 * PZ.u).toFixed(2) + 'px)';
      }
    };
  };

  // --- Arranque: fuentes cargadas, medidas hechas y luego window.seek(t) --------------------------------------------
  PZ.montar = function (iniciar, cuadro) {
    window.seek = function (t) {
      PZ.t = t;
      cuadro(t);
    };
    var carga = ['PZ Titulos', 'PZ Cuerpo'].map(function (nombre) {
      return document.fonts.load('400 40px "' + nombre + '"').catch(function () {
        PZ.aviso('No se pudo cargar la fuente «' + nombre + '»: se usa sans-serif del sistema.');
      });
    });
    Promise.all(carga)
      .then(function () { return document.fonts.ready; })
      .then(function () { return iniciar(); })
      .then(function () {
        window.seek(0);
        window.__duracion = PZ.D;
        window.__ancho = PZ.W;
        window.__alto = PZ.H;
        window.__listo = true;
      })
      .catch(function (e) {
        window.__error = 'Error al preparar la plantilla: ' + (e && e.message ? e.message : e);
        window.__listo = true;
      });
  };

  // Color de la pieza para las líneas del tipo «texto sobre fondo de marca» (lo usan varias plantillas).
  PZ.fondoPieza = function (color) {
    var p = document.getElementById('pieza');
    p.style.background = color;
    return p;
  };
})();
