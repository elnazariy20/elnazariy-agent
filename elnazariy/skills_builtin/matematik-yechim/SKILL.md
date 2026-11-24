---
name: matematik-yechim
description: Matematik masalani bosqichma-bosqich yechish va javobni asbob bilan tekshirish
---
# Matematik masala yechish

Qoida: har bir hisobni ASBOB bajaradi. Sen yechim yoʻlini tushuntirasan.

1. Masalani formulaga aylantir: nomaʼlumlar, shartlar, nima topiladi.
2. Mos `math_solve` vazifasi:
   - tenglama: task=solve, expr="x^2-5x+6=0"; sistema: expr="x+y=10; x-y=2", var="x,y"
   - tengsizlik: inequality; sonli ildiz: nsolve (point=boshlangʻich taxmin)
   - hosila: diff (order); integral: integrate (aniq: point="0,1", xosmas: "0,oo")
   - limit: limit (point="0", "0+", "oo"); qator: series; yigʻindi: sum (point="1,oo")
   - differensial tenglama: dsolve, expr="f(x).diff(x,2) + f(x) = 0"
   - matritsa: matrix_det / matrix_inv / matrix_eigen / matrix_rank, expr="[[1,2],[3,4]]"
   - sonlar: factorint, isprime; aniq qiymat: evaluate (digits=30)
3. Matnli masala (foiz, tezlik, ehtimollik, statistika) — `run_python` bilan hisobla,
   oraliq qiymatlarni print qil.
4. TEKSHIR: ildizni tenglamaga qoʻyib (`math_solve` evaluate yoki run_python), integralni
   diff bilan, natija maʼnoli ekanini (manfiy uzunlik yoʻq va h.k.).
5. Javob tuzilishi: Berilgan → Yechim (qadamlar, formulalar $...$ LaTeX bilan) → Javob (qalin).
