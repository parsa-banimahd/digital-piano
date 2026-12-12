import { readFile, writeFile } from "node:fs/promises";
import { SoundBankLoader } from "spessasynth_core";

const input = await readFile(process.argv[2]);
const buffer = input.buffer.slice(input.byteOffset, input.byteOffset + input.byteLength);
const bank = SoundBankLoader.fromArrayBuffer(buffer);
const result = await bank.writeSF2();
await writeFile(process.argv[3], new Uint8Array(result));
