// Etiquetas de valor compartidas por todas las bases (2026-09).
// Las .a .b .c .d son los valores perdidos extendidos de recode_missing:
//   .a en blanco | .b doble marca | .c hoja faltante | .d sin equivalente en la hoja impresa

label define nivel_acuerdo 1 "No es cierto" 2 "Poco cierto" 3 "Bastante cierto" 4 "Muy cierto", replace
label define nivel_acuerdo .a "En blanco" .b "Doble marca" .c "Hoja faltante" .d "Sin equivalente", add

label define freq 1 "Nunca" 2 "Rara vez" 3 "A veces" 4 "Siempre", replace
label define freq .a "En blanco" .b "Doble marca" .c "Hoja faltante" .d "Sin equivalente", add

label define sexo 1 "Hombre" 2 "Mujer" 3 "Prefiero no decir", replace
label define tipo_orig 1 "Forma A" 2 "Forma B", replace
label define grupo 1 "Control (CTR)" 2 "Tratamiento (TRT)", replace
label define grado_form 1 "4° - 5°" 2 "5° - 6°" 3 "6° - 7°" 4 "7° - 8°", replace
label define valid 0 "Inválido" 1 "Válido", replace
label define si_no 0 "No" 1 "Sí", replace
