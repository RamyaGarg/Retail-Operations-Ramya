const p = new Promise(resolve => {
  console.log('executor');
  resolve('done');
  console.log('after resolve');
});
p.then(v => console.log('then ' + v));
queueMicrotask(() => console.log('micro'));
setTimeout(() => console.log('timeout'), 0);
console.log('sync end');

// // 1- micro
// 2-executor
// 3-done
// 4-after resolve
// 5-then 
// 6-sync end
// 7-timeout