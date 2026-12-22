// Given an unsorted array of integers, return the length of the longest run of consecutive values, in any order. It must run in O(n).
 
 
 


// [100, 4, 200, 1, 3, 2]            -> 4   (1, 2, 3, 4)
// [0, 3, 7, 2, 5, 8, 4, 6, 0, 1]    -> 9   (0 through 8)
// [1, 1, 1] 


sort(arr.begin() , arr.end();
)
int i = 0;
int count = 0

while( i < n-1){
    if( arr[i] + 1 = arr[i+1] ){
        count++;
    }
    i++;
}