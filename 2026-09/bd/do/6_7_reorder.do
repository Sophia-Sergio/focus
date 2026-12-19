// =============================================================================
// Reordenamiento 6-7 y 7-8 (68 preguntas): forma B -> orden de la forma A
//
// Criterio
//   Las formas A y B tienen las MISMAS 68 preguntas, pero impresas en distinto orden.
//   Se compararon los textos de los instrumentos (Control y Tratamiento, 6-7 y 7-8 son
//   idénticos): en ninguna posición coinciden A y B.
//     Forma A: 1-49 certeza ("Nivel de acuerdo con…")  | 50-68 frecuencia ("Con qué frecuencia…")
//     Forma B: 1-19 frecuencia                          | 20-68 certeza
//   El orden común es el de la forma A. La pregunta k de A está en la forma B en:
//     k = 1..49   ->  posición k + 19      (bloque de certeza: B20..B68)
//     k = 50..68  ->  posición k - 49      (bloque de frecuencia: B1..B19)
//   La misma regla está en equivalencias.csv (columnas pos_A y pos_B).
//
// Solo se mueven las respuestas de las encuestas forma B (tipo_orig == 2); las de forma A
// quedan igual. Los valores perdidos .a-.d se copian tal cual.
// Se corre con las 4 bases (6-7 y 7-8, A y B) ya apiladas; p1..p68 vienen en orden impreso.
// =============================================================================

local n    68
local cert 49

forvalues k = 1/`n' {
    local pos = cond(`k' <= `cert', `k' + 19, `k' - `cert')
    gen byte c`k' = p`k'
    replace c`k' = p`pos' if tipo_orig == 2
}
drop p1-p`n'
forvalues k = 1/`n' {
    rename c`k' p`k'
}
order p1-p`n', last
