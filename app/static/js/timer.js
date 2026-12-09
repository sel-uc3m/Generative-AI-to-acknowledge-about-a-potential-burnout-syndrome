class SessionTimer {
            constructor() {
                this.sessionDuration = 30; // 30 minutos
                this.startTime = new Date();
                this.endTime = new Date(this.startTime.getTime() + (this.sessionDuration * 60 * 1000));

                this.timeRemainingElement = document.getElementById('timeRemaining');

                this.init();
            }

            init() {
                // Actualizar cada segundo
                setInterval(() => {
                    this.updateTimer();
                }, 1000);

                // Actualización inicial
                this.updateTimer();
            }

            formatTime(date) {
                return date.toLocaleTimeString('es-ES', {
                    hour: '2-digit',
                    minute: '2-digit',
                    second: '2-digit'
                });
            }

            updateTimer() {
                const now = new Date();
                const timeLeft = this.endTime - now;

                if (timeLeft <= 0) {
                    this.timeRemainingElement.textContent = '00:00';
                    this.timeRemainingElement.className = 'fw-bold text-danger';

                    // Mostrar alerta de sesión expirada
                    this.showExpiredAlert();
                    return;
                }

                const minutes = Math.floor(timeLeft / (1000 * 60));
                const seconds = Math.floor((timeLeft % (1000 * 60)) / 1000);

                this.timeRemainingElement.textContent =
                    `${minutes.toString().padStart(2, '0')}:${seconds.toString().padStart(2, '0')}`;

                // Actualizar barra de progreso
                const totalTime = this.sessionDuration * 60 * 1000;
                const elapsed = now - this.startTime;
                const progressPercent = Math.max(0, 100 - (elapsed / totalTime * 100));

                // Cambiar colores según el tiempo restante
                if (minutes <= 5) {
                    this.timeRemainingElement.className = 'fw-bold text-danger';
                } else if (minutes <= 10) {
                    this.timeRemainingElement.className = 'fw-bold text-warning';
                } else {
                    this.timeRemainingElement.className = 'fw-bold text-success';
                }
            }

            showExpiredAlert() {
                const cardElement = document.getElementById('sessionTimer');
                cardElement.className = 'card border-danger shadow-sm';
                cardElement.querySelector('.card-header').className = 'card-header bg-danger text-white d-flex align-items-center';
                cardElement.querySelector('.card-header h6').innerHTML = '<i class="fas fa-exclamation-triangle me-2"></i>Sesión Expirada';

                // Opcional: mostrar alerta
                if (!this.alertShown) {
                    this.alertShown = true;
                    alert('¡Tu sesión ha expirado! Serás redirigido al login.');
                }
            }
        }

        // Inicializar el temporizador cuando se carga la página
        document.addEventListener('DOMContentLoaded', function() {
            new SessionTimer();
        });