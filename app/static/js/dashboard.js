const questionSelect = document.getElementById('question-select');
const lastSubmitSelect = document.getElementById('last-submit-select');
const roleSelect = document.getElementById('role-select');
const genderSelect = document.getElementById('gender-select');

// Definir orden y colores fijos
const orderedValues = ["Nunca", "Raramente", "Algunas veces", "A menudo", "Siempre"];
const valueColors = {
    "Nunca": "#B33202",          // rojo
    "Raramente": "#FF8000",      // naranja
    "Algunas veces": "#FFC107",  // amarillo
    "A menudo": "#89F03C",       // verde claro
    "Siempre": "#27B302"         // verde oscuro
};

questionSelect.addEventListener('change', () => {
    const selectedValue = questionSelect.value;

    $.ajax({
        type: 'POST',
        url: `/filter_by_question`,
        data: { question: selectedValue },
        success: function(response) {
            // Update the line chart with the filtered data
            var data = response;
            var categories = [...new Set(data.map(item => item.category))];
            var dates = [...new Set(data.map(item => item.date))];
            var values = [...new Set(data.map(item => item.value))];
            var scores = [...new Set(data.map(item => item.score))];
            // Prepare data for sub-bar charts
            var subChartData = {};
            categories.forEach(function(category) {
                subChartData[category] = {};
                dates.forEach(function(date) {
                    subChartData[category][date] = {};
                    values.forEach(function(value) {
                        subChartData[category][date][value] = 0;
                    });
                });
            });

            // Calculate data for sub-bar charts
            data.forEach(function(item) {
                subChartData[item.category][item.date][item.value]++;
            });

            // Prepare data for main chart
            var myChartData = {
                labels: categories,
                datasets: []
            };

            orderedValues.forEach(function(value) {
                var dataset = {
                    label: value,
                    data: [],
                    backgroundColor: valueColors[value],
                    borderColor: valueColors[value],
                    borderWidth: 0,
                    hoverBackgroundColor: valueColors[value],
                    hoverBorderColor: valueColors[value],
                    barPercentage: 0.5
        };

    categories.forEach(function(category) {
        var count = 0;
        dates.forEach(function(date) {
            if (subChartData[category][date][value] !== undefined) {
                count += subChartData[category][date][value];
            }
        });
        dataset.data.push(count);
    });

    myChartData.datasets.push(dataset);
});



            myChart.data = myChartData;
            myChart.update();
        },
        error: function(error) {

        }
    });
});


lastSubmitSelect.addEventListener('change', () => {
    const selectedValue = lastSubmitSelect.value;
    $.ajax({
        type: 'POST',
        url: `/filter_by_last_submit`,
        data: { lastSubmitSelect: selectedValue },
        success: function(response) {
            // Update the line chart with the filtered data
            var data = response;
            var categories = [...new Set(data.map(item => item.category))];
            var dates = [...new Set(data.map(item => item.date))];
            var values = [...new Set(data.map(item => item.value))];

            // Prepare data for sub-bar charts
            var subChartData = {};
            categories.forEach(function(category) {
                subChartData[category] = {};
                dates.forEach(function(date) {
                    subChartData[category][date] = {};
                    values.forEach(function(value) {
                        subChartData[category][date][value] = 0;
                    });
                });
            });

            // Calculate data for sub-bar charts
            data.forEach(function(item) {
                subChartData[item.category][item.date][item.value]++;
            });

            // Prepare data for main chart
            var myChartData = {
                labels: categories,
                datasets: []
            };

            orderedValues.forEach(function(value) {
    var dataset = {
        label: value,
        data: [],
        backgroundColor: valueColors[value],
        borderColor: valueColors[value],
        borderWidth: 0,
        hoverBackgroundColor: valueColors[value],
        hoverBorderColor: valueColors[value],
        barPercentage: 0.5
    };

    categories.forEach(function(category) {
        var count = 0;
        dates.forEach(function(date) {
            if (subChartData[category][date][value] !== undefined) {
                count += subChartData[category][date][value];
            }
        });
        dataset.data.push(count);
    });

    myChartData.datasets.push(dataset);
});



            myChart.data = myChartData;
            myChart.update();
        },
        error: function(error) {

        }
    });
});

roleSelect.addEventListener('change', () => {
    const selectedValue = roleSelect.value;
    $.ajax({
    type: 'POST',
    url: `/filter_by_role`,
    data: { role: selectedValue },
    success: function(response) {
        var data = response;
        var categories = [...new Set(data.map(item => item.category))];
        var dates = [...new Set(data.map(item => item.date))];
        var values = [...new Set(data.map(item => item.value))];

        // Prepare data for sub-bar charts
        var subChartData = {};
        categories.forEach(function(category) {
            subChartData[category] = {};
            dates.forEach(function(date) {
                subChartData[category][date] = {};
                values.forEach(function(value) {
                    subChartData[category][date][value] = 0;
                });
            });
        });

        // Calculate data for sub-bar charts
        data.forEach(function(item) {
            subChartData[item.category][item.date][item.value]++;
        });

        // Prepare data for main chart
        var myChartData = {
            labels: categories,
            datasets: []
        };

        orderedValues.forEach(function(value) {
    var dataset = {
        label: value,
        data: [],
        backgroundColor: valueColors[value],
        borderColor: valueColors[value],
        borderWidth: 0,
        hoverBackgroundColor: valueColors[value],
        hoverBorderColor: valueColors[value],
        barPercentage: 0.5
    };

    categories.forEach(function(category) {
        var count = 0;
        dates.forEach(function(date) {
            if (subChartData[category][date][value] !== undefined) {
                count += subChartData[category][date][value];
            }
        });
        dataset.data.push(count);
    });

    myChartData.datasets.push(dataset);
});



        myChart.data = myChartData;
        myChart.update();
    },
    error: function(error) {

    }
});

});



genderSelect.addEventListener('change', () => {
    const selectedValue = genderSelect.value;
    $.ajax({
    type: 'POST',
    url: `/filter_by_gender`,
    data: { gender: selectedValue },
    success: function(response) {
        // Update the line chart with the filtered data
        var data = response;
        var categories = [...new Set(data.map(item => item.category))];
        var dates = [...new Set(data.map(item => item.date))];
        var values = [...new Set(data.map(item => item.value))];

        // Prepare data for sub-bar charts
        var subChartData = {};
        categories.forEach(function(category) {
            subChartData[category] = {};
            dates.forEach(function(date) {
                subChartData[category][date] = {};
                values.forEach(function(value) {
                    subChartData[category][date][value] = 0;
                });
            });
        });

        // Calculate data for sub-bar charts
        data.forEach(function(item) {
            subChartData[item.category][item.date][item.value]++;
        });

        // Prepare data for main chart
        var myChartData = {
            labels: categories,
            datasets: []
        };

        orderedValues.forEach(function(value) {
    var dataset = {
        label: value,
        data: [],
        backgroundColor: valueColors[value],
        borderColor: valueColors[value],
        borderWidth: 0,
        hoverBackgroundColor: valueColors[value],
        hoverBorderColor: valueColors[value],
        barPercentage: 0.5
    };

    categories.forEach(function(category) {
        var count = 0;
        dates.forEach(function(date) {
            if (subChartData[category][date][value] !== undefined) {
                count += subChartData[category][date][value];
            }
        });
        dataset.data.push(count);
    });

    myChartData.datasets.push(dataset);
});



        myChart.data = myChartData;
        myChart.update();
    },
    error: function(error) {

    }
});

});

