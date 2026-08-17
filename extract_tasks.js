(async () => {
    const CONFIG = {
        daySelector: 'td[data-region="day"]',
        eventSelector: 'li[data-region="event-item"]',
        eventLinkSelector: '[data-action="view-event"]',
        eventNameSelector: '.eventname',
        courseSeparator: ' - 9º GRADO'
    };

    const hoy = new Date();
    hoy.setHours(0, 0, 0, 0);

    const formatearFecha = (fecha) =>
        fecha.toLocaleDateString('es-HN', {
            day: 'numeric',
            month: 'long'
        });

    const obtenerMateria = (titulo) => {
        const indice = titulo.indexOf(CONFIG.courseSeparator);

        if (indice === -1) {
            return titulo.split(':')[0].trim();
        }

        return titulo.substring(0, indice).trim();
    };

    const obtenerFechaDelDia = (elemento) => {
        const timestamp = Number(elemento.dataset.dayTimestamp);

        if (!timestamp) return null;

        const fecha = new Date(timestamp * 1000);
        fecha.setHours(0, 0, 0, 0);

        return fecha;
    };

    const dias = [
        ...document.querySelectorAll(CONFIG.daySelector)
    ];

    const eventosEncontrados = [];

    for (const dia of dias) {
        const fecha = obtenerFechaDelDia(dia);

        if (!fecha || fecha <= hoy) continue;

        const eventos = [
            ...dia.querySelectorAll(CONFIG.eventSelector)
        ];

        for (const evento of eventos) {
            const enlace = evento.querySelector(
                CONFIG.eventLinkSelector
            );

            if (!enlace) continue;

            eventosEncontrados.push({
                fecha,
                eventId: enlace.dataset.eventId,
                url: enlace.href
            });
        }
    }

    if (eventosEncontrados.length === 0) {
        return {
            hoy: hoy.toLocaleDateString('es-HN'),
            cantidad: 0,
            mensaje: '',
            tareas: []
        };
    }

    const resultados = [];

    for (const evento of eventosEncontrados) {
        try {
            const respuesta = await fetch(evento.url);

            if (!respuesta.ok) continue;

            const html = await respuesta.text();

            const documento =
                new DOMParser().parseFromString(
                    html,
                    'text/html'
                );

            const titulo = documento.title || '';
            const materia = obtenerMateria(titulo);

            if (!materia) continue;

            resultados.push({
                materia,
                fecha: evento.fecha,
                eventId: evento.eventId
            });

        } catch (error) {
            console.error(
                `Error procesando evento ${evento.eventId}:`,
                error
            );
        }
    }

    const unicos = new Map();

    for (const resultado of resultados) {
        const clave =
            `${resultado.materia}|${resultado.fecha.toISOString()}`;

        if (!unicos.has(clave)) {
            unicos.set(clave, resultado);
        }
    }

    const tareas = [...unicos.values()];

    tareas.sort(
        (a, b) => a.fecha - b.fecha
    );

    const mensaje = [
        '📚 TAREAS PRÓXIMAS',
        '',
        ...tareas.map(
            tarea =>
                `• ${tarea.materia} — ${formatearFecha(tarea.fecha)}`
        )
    ].join('\n');

    return {
        hoy: hoy.toLocaleDateString('es-HN'),
        cantidad: tareas.length,
        mensaje,
        tareas: tareas.map(tarea => ({
            materia: tarea.materia,
            fecha: formatearFecha(tarea.fecha)
        }))
    };
})();
