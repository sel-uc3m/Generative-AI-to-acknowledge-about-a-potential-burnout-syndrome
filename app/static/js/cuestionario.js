function submutAnswers() {
    const currentLang = document.documentElement.lang || "es";
    const checkedInputs = document.querySelectorAll('input[type="radio"]:checked');

    let data = [];

    checkedInputs.forEach(input => {
        // Extraer ID de la pregunta del nombre 'q123' -> 123
        const questionId = input.name.replace('q', '');
        data.push({
            answer: input.value,
            question_id: parseInt(questionId),
            choice_id: input.id,
        });
    });

    const urlParams = new URLSearchParams(window.location.search);
    const questionnaireType = urlParams.get("questionaire") || "short";

    var modal = document.getElementById("submitMessageModal");
    const modalContent = modal.querySelector(".modal-content");

    modalContent.innerHTML = `
      <span id="closeMessageModal" class="close">&times;</span>
      <h2>${TRANSLATIONS.submitted}</h2>
      <div class="d-flex flex-column align-items-center mt-4 mb-5">
        <span class="mt-3">${TRANSLATIONS.saving_answers}</span>
      </div>
    `;
    modal.style.display = "block";

    // Cerrar modal
    document.getElementById("closeMessageModal").onclick = function () {
        modal.style.display = "none";
    };

    window.onclick = function (event) {
        if (event.target == modal) {
            modal.style.display = "none";
        }
    };

    // 1. Primero guardar respuestas
    fetch(`/submit_answers?questionaire=${questionnaireType}`, {
        method: "POST",
        body: JSON.stringify({ data: data, lang: currentLang }),
        headers: {
            "Content-Type": "application/json",
        },
    })
        .then((response) => {
            if (!response.ok) {
                throw new Error(TRANSLATIONS.network_error);
            }
            return response.json();
        })
        .then((responseData) => {
            // 2. Luego generar diagnóstico con streaming
            modalContent.innerHTML = `
        <span id="closeMessageModal" class="close">&times;</span>
        <h2>${TRANSLATIONS.submitted}</h2>
        <div class="d-flex flex-column align-items-center mt-4 mb-5">
        <div class="diagnosis-content" id="diagnosisContent"></div>
      `;

            // Re-configurar cierre del modal
            document.getElementById("closeMessageModal").onclick = function () {
                modal.style.display = "none";
            };

            // Iniciar streaming de diagnóstico
            streamDiagnosis(responseData.results, currentLang);
        })
        .catch((error) => {
            console.error("Error:", error);

            modalContent.innerHTML = `
        <span id="closeMessageModal" class="close">&times;</span>
        <h2>${TRANSLATIONS.error_title}</h2>
        <p style="color: red;">${TRANSLATIONS.error_processing}</p>`;

            document.getElementById("closeMessageModal").onclick = function () {
                modal.style.display = "none";
            };
        });
}

async function streamDiagnosis(results, language) {
    const diagnosisContent = document.getElementById("diagnosisContent");
    const modal = document.getElementById("submitMessageModal");
    const modalContent = modal.querySelector(".modal-content");

    try {
        const response = await fetch("/get_diagnosis", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
            },
            body: JSON.stringify({ results: results, lang: language }),
        });

        if (!response.ok) {
            throw new Error(TRANSLATIONS.network_error);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let accumulatedHTML = ""; // Acumular HTML completo

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            const chunk = decoder.decode(value, { stream: true });
            accumulatedHTML += chunk;
            // Renderizar el HTML acumulado completo en cada iteración
            diagnosisContent.innerHTML = accumulatedHTML;
            // Scroll automático al final
            diagnosisContent.scrollTop = diagnosisContent.scrollHeight;
        }

        // Agregar botón de recomendaciones al final
        diagnosisContent.innerHTML += `
            <div class="mt-4 text-center">
                <button id="getRecommendationsBtn" class="btn btn-primary">
                    ${TRANSLATIONS.get_recommendations}
                </button>
            </div>
        `;

        // Event listener para el botón de recomendaciones
        document
            .getElementById("getRecommendationsBtn")
            .addEventListener("click", function () {
                this.disabled = true;
                this.innerHTML = `<span class="spinner-border spinner-border-sm me-2"></span>${TRANSLATIONS.loading_recommendations}`;
                streamRecommendations(results, language);
            });
    } catch (error) {
        console.error("Error:", error);
        diagnosisContent.innerHTML = `
            <p style="color: red;">${TRANSLATIONS.error_processing}</p>`;
    }
}

async function streamRecommendations(results, language) {
    const diagnosisContent = document.getElementById("diagnosisContent");
    const recommendationsBtn = document.getElementById("getRecommendationsBtn");

    if (!diagnosisContent || !recommendationsBtn) {
        console.error("No se encontraron los elementos necesarios");
        return;
    }

    recommendationsBtn.disabled = true;

    try {
        const response = await fetch("/get_recommendations", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
            },
            body: JSON.stringify({ results: results, lang: language }),
        });

        if (!response.ok) {
            throw new Error(TRANSLATIONS.network_error);
        }

        // Ocultar botón y agregar separador
        recommendationsBtn.style.display = "none";
        diagnosisContent.innerHTML += `<hr class="my-4"><h3>${TRANSLATIONS.recommendations_title}</h3>`;

        // Crear contenedor para recomendaciones
        const recsContainer = document.createElement("div");
        recsContainer.id = "recommendationsContainer";
        diagnosisContent.appendChild(recsContainer);

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let accumulatedHTML = ""; // Acumular HTML completo

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            const chunk = decoder.decode(value, { stream: true });
            accumulatedHTML += chunk;
            // Renderizar el HTML acumulado completo
            recsContainer.innerHTML = accumulatedHTML;
            // Scroll automático
            diagnosisContent.scrollTop = diagnosisContent.scrollHeight;
        }
    } catch (error) {
        console.error("Error:", error);
        recommendationsBtn.innerHTML = TRANSLATIONS.get_recommendations;
        recommendationsBtn.disabled = false;
        alert(TRANSLATIONS.error_recommendations);
    }
}

document.addEventListener("DOMContentLoaded", function () {
    const submitBtn = document.getElementById("submitBTN");
    if (submitBtn) {
        submitBtn.addEventListener("click", function (e) {
            e.preventDefault();
            submutAnswers();
        });
    }
});
