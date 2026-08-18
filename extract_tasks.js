(async () => {
    const CONFIG = {
        daySelector: 'td[data-region="day"]',
        eventSelector: 'li[data-region="event-item"]',
        eventLinkSelector: '[data-action="view-event"]',
        courseSeparator: ' - 9º GRADO'
    };

    const hoy = new Date();
    hoy.setHours(0, 0, 0, 0);

    const manana = new Date(hoy);
    manana.setDate(manana.getDate() + 1);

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

    const limpiarTexto = (texto) => texto.replace(/\s+/g, ' ').trim();

    const obtenerNombreTarea = (documento, tituloPagina) => {
        const selectores = [
            'h1',
            '.page-header-headings h1',
            '#page-header h1',
            '.activity-header h1',
            '.activityname'
        ];

        for (const selector of selectores) {
            const elemento = documento.querySelector(selector);

            if (elemento) {
                const texto = limpiarTexto(elemento.innerText);

                if (texto && !/moodle|calendario|calendar/i.test(texto)) {
                    return texto;
                }
            }
        }

        const nombre = tituloPagina.replace(/\s*-\s*ITEE.*$/i, '').trim();

        if (nombre) {
            const partes = nombre.split(' - ');
            return partes.length > 1 ? partes[partes.length - 1].trim() : nombre;
        }

        return 'Tarea sin nombre';
    };

    const eventosEncontrados = [];

    for (const dia of document.querySelectorAll(CONFIG.daySelector)) {
        const fecha = obtenerFechaDelDia(dia);

        // Excluye las fechas anteriores y el día de hoy.
        if (!fecha || fecha <= hoy) continue;

        for (const evento of dia.querySelectorAll(CONFIG.eventSelector)) {
            const enlace = evento.querySelector(CONFIG.eventLinkSelector);

            if (enlace) {
                eventosEncontrados.push({
                    fecha,
                    eventId: enlace.dataset.eventId,
                    url: enlace.href
                });
            }
        }
    }

    const resultados = [];

    for (const evento of eventosEncontrados) {
        try {
            const respuesta = await fetch(evento.url);

            if (!respuesta.ok) continue;

            const documento = new DOMParser().parseFromString(
                await respuesta.text(),
                'text/html'
            );
            const tituloPagina = documento.title || '';

            resultados.push({
                materia: obtenerMateria(tituloPagina),
                tarea: obtenerNombreTarea(documento, tituloPagina),
                fecha: evento.fecha,
                eventId: evento.eventId
            });
        } catch (error) {
            console.error('Error procesando evento:', evento.eventId, error);
        }
    }

    const unicos = new Map();

    for (const resultado of resultados) {
        const clave = [
            resultado.materia,
            resultado.tarea,
            resultado.fecha.toISOString()
        ].join('|');

        if (!unicos.has(clave)) unicos.set(clave, resultado);
    }

    const tareas = [...unicos.values()].sort((a, b) => a.fecha - b.fecha);
    const tareasManana = tareas.filter(
        tarea => tarea.fecha.getTime() === manana.getTime()
    );

    let mensaje;

    if (tareasManana.length > 0) {
        mensaje = [
            '⚠️ TAREAS PARA MAÑANA',
            '',
            ...tareasManana.map(tarea => ` ${tarea.materia}\n ${tarea.tarea}`)
        ].join('\n\n');
    } else if (tareas.length > 0) {
        mensaje = [
            '📚 TAREAS PRÓXIMAS',
            '',
            ...tareas.map(
                tarea => ` ${tarea.materia}\n ${tarea.tarea}\n ${formatearFecha(tarea.fecha)}`
            )
        ].join('\n\n');
    } else {
        mensaje = '📋 REVISIÓN DEL CALENDARIO\n\nNo se encontraron tareas futuras.';
    }

    console.log(mensaje);

    return {
        hoy: formatearFecha(hoy),
        cantidad: tareas.length,
        cantidadManana: tareasManana.length,
        mensaje,
        tareas: tareas.map(tarea => ({
            materia: tarea.materia,
            tarea: tarea.tarea,
            fecha: formatearFecha(tarea.fecha)
        }))
    };
})();
