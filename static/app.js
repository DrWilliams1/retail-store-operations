// Progressive enhancement for a multi-item basket; all validation stays on the server.
const basket = document.querySelector('#basket-lines');
const add = document.querySelector('#add-line');
if (basket && add) {
  add.addEventListener('click', () => {
    if (basket.children.length >= 50) return;
    const row = basket.firstElementChild.cloneNode(true);
    row.querySelector('input[name="quantity"]').value = '1';
    basket.appendChild(row);
    row.querySelector('select').focus();
  });
  basket.addEventListener('click', event => {
    if (event.target.classList.contains('remove-line') && basket.children.length > 1) {
      event.target.closest('.basket-line').remove();
    }
  });
}
